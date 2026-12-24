#!/usr/bin/env python3
"""Metadata and 64-KiB range audit for supplemental Wesker references.
# Free, metadata-only preflight before any full-source processing.

This tool never downloads a full source file. It records only video metadata,
a small range-probe checksum, and the chosen public proxy endpoint.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

INSTANCES = (
    "https://yt.chocolatemoo53.com",
    "https://invidious.nerdvpn.de",
    "https://invidious.tiekoetter.com",
)
CANDIDATES = {
    "1cI-5hFX5vs": "wesker",
    "WMwswv1fF10": "wesker",
    # Generic compilation title; keep video-level visual identity gate for its Wesker segment.
    "S8xVILc31i4": "",
    "AVCRhrd4LKE": "wesker",
    "7biZHu3cGV4": "wesker",
    "Wr1wB_6m5Gs": "wesker",
    "JS_rowAAij0": "wesker",
    "u6navhBUmyM": "wesker",
    "h22QPSrEU2w": "",
    # Full combat-animation source; metadata title is generic, so use visual identity gating.
    "F3fLQSVtlL0": "",
    "7S4Jkuqqr3U": "wesker",
    "LZ78DIP4HiY": "",
    "RkeDuc_5Sio": "wesker",
    "8hyYq-13p3Q": "wesker",
}
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130 Safari/537.36"


def get_json(url: str) -> dict[str, Any]:
    last: Exception | None = None
    for attempt in range(1, 4):
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=35) as response:
                obj = json.loads(response.read(4_000_000).decode("utf-8", "replace"))
            if not isinstance(obj, dict):
                raise RuntimeError("metadata response is not a JSON object")
            return obj
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code not in (403, 408, 425, 429, 500, 502, 503, 504) or attempt == 3:
                raise
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last = exc
            if attempt == 3:
                raise
        time.sleep((2, 5, 9)[attempt - 1])
    raise RuntimeError(f"metadata retries exhausted: {last}")


def quality_height(item: dict[str, Any]) -> int:
    for value in (item.get("resolution"), item.get("qualityLabel")):
        if isinstance(value, str):
            match = re.search(r"(\d{3,4})p", value)
            if match:
                return int(match.group(1))
            match = re.search(r"x(\d{3,4})", value)
            if match:
                return int(match.group(1))
    return 0


def select_format(metadata: dict[str, Any]) -> dict[str, Any]:
    rows = [
        x for x in metadata.get("adaptiveFormats", [])
        if isinstance(x, dict)
        and x.get("itag") is not None
        and str(x.get("type") or "").lower().startswith("video/mp4")
        and quality_height(x) >= 480
    ]
    if not rows:
        raise RuntimeError("no 480p-or-higher adaptive MP4 stream")
    capped = [x for x in rows if quality_height(x) <= 720]
    return max(capped or rows, key=lambda x: (quality_height(x), int(x.get("fps") or 0), int(x.get("bitrate") or 0)))


def probe_range(instance: str, video_id: str, itag: Any) -> dict[str, Any]:
    query = urllib.parse.urlencode({"id": video_id, "itag": str(itag), "local": "true"})
    url = instance.rstrip("/") + "/latest_version?" + query
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "video/mp4,*/*;q=0.8",
        "Accept-Encoding": "identity",
        "Range": "bytes=0-65535",
        "Referer": instance + "/",
        "Origin": instance,
    })
    with urllib.request.urlopen(req, timeout=60) as response:
        if response.status != 206:
            raise RuntimeError(f"expected HTTP 206; got {response.status}")
        content_range = response.headers.get("Content-Range", "")
        match = re.fullmatch(r"bytes\s+0-65535/(\d+)", content_range.strip())
        sample = response.read(65537)
        if not match or len(sample) != 65536:
            raise RuntimeError(f"invalid 64-KiB range response: {content_range!r}, bytes={len(sample)}")
        return {
            "status": 206,
            "content_range": content_range,
            "sample_bytes": len(sample),
            "sample_sha256": hashlib.sha256(sample).hexdigest(),
            "stream_bytes": int(match.group(1)),
        }


def audit_one(video_id: str, required_hint: str) -> dict[str, Any]:
    failures = []
    for instance in INSTANCES:
        try:
            metadata = get_json(f"{instance}/api/v1/videos/{video_id}?local=true")
            if metadata.get("videoId") != video_id:
                raise RuntimeError(f"video ID mismatch: {metadata.get('videoId')!r}")
            title = str(metadata.get("title") or "")
            if required_hint and required_hint not in title.lower():
                raise RuntimeError(f"title does not contain required hint {required_hint!r}: {title!r}")
            duration = int(metadata.get("lengthSeconds") or 0)
            if duration <= 0:
                raise RuntimeError("duration missing")
            fmt = select_format(metadata)
            byte_probe = probe_range(instance, video_id, fmt["itag"])
            return {
                "video_id": video_id,
                "status": "PASS_METADATA_AND_RANGE",
                "title": title,
                "duration_seconds": duration,
                "selected_itag": str(fmt["itag"]),
                "resolution": fmt.get("resolution") or fmt.get("qualityLabel"),
                "fps": fmt.get("fps"),
                "bitrate": fmt.get("bitrate"),
                "instance": instance,
                "range_probe": byte_probe,
                "title_hint_required": required_hint or None,
                "identity_gate_note": "Metadata/title is not identity proof; full pose capture must still pass the 0.55 appearance gate.",
            }
        except Exception as exc:
            failures.append({"instance": instance, "error": f"{type(exc).__name__}: {str(exc)[:500]}"})
    return {
        "video_id": video_id,
        "status": "UNAVAILABLE_OR_REJECTED",
        "required_title_hint": required_hint or None,
        "failures": failures,
    }


def main() -> int:
    output = Path("wesker-candidate-probe")
    output.mkdir(parents=True, exist_ok=True)
    records = []
    for video_id, hint in CANDIDATES.items():
        print(f"=== CANDIDATE {video_id} ===", flush=True)
        result = audit_one(video_id, hint)
        records.append(result)
        print(json.dumps(result, indent=2), flush=True)
    report = {
        "schema_version": 1,
        "purpose": "supplemental Wesker source metadata and 64-KiB range probe only; minimum 480p MP4 accepted for a short dedicated move reference",
        "minimum_resolution_height": 480,
        "new_focus": [
            {"video_id": "F3fLQSVtlL0", "useful_windows": ["04:29-05:51 player Wesker melee", "18:20-23:05 main-story Wesker combat"]},
            {"video_id": "7S4Jkuqqr3U", "useful_window": "Wesker-focused combat move compilation"},
            {"video_id": "LZ78DIP4HiY", "useful_window": "Wesker melee sequence from Jill perspective"},
        ],
        "full_videos_downloaded": False,
        "raw_frames_downloaded": False,
        "sources": records,
        "passed_count": sum(x["status"] == "PASS_METADATA_AND_RANGE" for x in records),
    }
    (output / "candidate-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0 if report["passed_count"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
