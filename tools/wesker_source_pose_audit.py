#!/usr/bin/env python3
"""Ephemeral, source-only Wesker pose audit.

This is an independently written utility for a public, free GitHub runner. It
does not import or copy any private S08 project code. The full MP4 exists only
in the ephemeral runner and is deleted by the workflow. Artifacts contain
body-relative numeric pose tracks and per-block gate statistics only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import cv2
import mediapipe as mp
import numpy as np

VIDEO_ID = "h22QPSrEU2w"
INSTANCES = (
    "https://yt.chocolatemoo53.com",
    "https://invidious.nerdvpn.de",
    "https://invidious.tiekoetter.com",
)
SOURCE_TITLE_HINTS = {
    "h22QPSrEU2w": "",
    "LO8V2A_jOHw": "wesker",
    "5lhVXx06wM4": "wesker",
    "U7uzHgWO7xg": "wesker",
}
INSTANCE = "https://yt.chocolatemoo53.com"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130 Safari/537.36"
SAMPLE_FPS = 15
BLOCK_SECONDS = 15
BLOCK_FRAMES = SAMPLE_FPS * BLOCK_SECONDS
IDENTITY_THRESHOLD = 0.55
IDENTITY_RATE_THRESHOLD = 0.20
CHUNK_BYTES = 2 * 1024 * 1024
RETRIES = 5


def get_json(url: str) -> dict[str, Any]:
    """Retry transient Invidious rate-limit and gateway responses with bounded backoff."""
    last_error: Exception | None = None
    for attempt in range(1, 4):
        req = urllib.request.Request(
            url,
            headers={"User-Agent": UA, "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=35) as response:
                obj = json.loads(response.read(4_000_000).decode("utf-8", "replace"))
            if not isinstance(obj, dict):
                raise RuntimeError("Invidious returned non-object metadata")
            return obj
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code not in (403, 408, 425, 429, 500, 502, 503, 504) or attempt == 3:
                raise
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_error = exc
            if attempt == 3:
                raise
        delay = (3, 8, 15)[attempt - 1]
        print(f"METADATA_RETRY {attempt}/3 after {last_error}; waiting {delay}s", flush=True)
        time.sleep(delay)
    raise RuntimeError("Invidious metadata retries exhausted") from last_error


def get_metadata_with_fallback(video_id: str) -> tuple[dict[str, Any], str]:
    """Try the previously verified public instances in order; retain strict video-ID matching."""
    global INSTANCE
    failures = []
    for instance in INSTANCES:
        INSTANCE = instance
        url = f"{INSTANCE}/api/v1/videos/{video_id}?local=true"
        try:
            metadata = get_json(url)
            if metadata.get("videoId") != video_id:
                raise RuntimeError(
                    f"metadata ID mismatch: expected {video_id}, got {metadata.get('videoId')!r}"
                )
            print(f"METADATA_INSTANCE_SELECTED {INSTANCE}", flush=True)
            return metadata, INSTANCE
        except Exception as exc:
            failures.append({
                "instance": instance,
                "error": type(exc).__name__ + ": " + str(exc)[:400],
            })
            print(f"METADATA_INSTANCE_FAILED {instance}: {type(exc).__name__}: {exc}", flush=True)
    raise RuntimeError("All verified Invidious metadata instances failed: " + json.dumps(failures))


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


def select_video_format(metadata: dict[str, Any]) -> dict[str, Any]:
    rows = [
        item for item in (metadata.get("adaptiveFormats") or [])
        if isinstance(item, dict)
        and item.get("itag") is not None
        and str(item.get("type") or "").lower().startswith("video/mp4")
        and quality_height(item) > 0
    ]
    if not rows:
        raise RuntimeError("No adaptive MP4 video stream was advertised")
    capped = [item for item in rows if quality_height(item) <= 720]
    return max(
        capped or rows,
        key=lambda item: (
            quality_height(item),
            int(item.get("fps") or 0),
            int(item.get("bitrate") or 0),
        ),
    )


def media_url(itag: Any) -> str:
    query = urllib.parse.urlencode({"id": VIDEO_ID, "itag": str(itag), "local": "true"})
    return INSTANCE.rstrip("/") + "/latest_version?" + query


def parse_range(value: str) -> tuple[int, int, int]:
    match = re.fullmatch(r"bytes\s+(\d+)-(\d+)/(\d+)", value.strip())
    if not match:
        raise RuntimeError(f"Invalid Content-Range: {value!r}")
    return tuple(int(part) for part in match.groups())


def probe_stream(url: str) -> tuple[int, dict[str, Any]]:
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "video/mp4,*/*;q=0.8",
        "Accept-Encoding": "identity",
        "Range": "bytes=0-65535",
        "Referer": INSTANCE + "/",
        "Origin": INSTANCE,
    })
    with urllib.request.urlopen(req, timeout=45) as response:
        if response.status != 206:
            raise RuntimeError(f"Expected HTTP 206, got {response.status}")
        start, end, total = parse_range(response.headers.get("Content-Range", ""))
        sample = response.read(65537)
        if start != 0 or end != 65535 or len(sample) != 65536:
            raise RuntimeError("Range probe body/headers did not match the requested 64 KiB")
        return total, {
            "status": response.status,
            "content_range": response.headers.get("Content-Range"),
            "sample_bytes": len(sample),
            "sample_sha256": hashlib.sha256(sample).hexdigest(),
        }


def download_complete(url: str, total: int, target: Path) -> dict[str, Any]:
    partial = target.with_suffix(target.suffix + ".part")
    partial.unlink(missing_ok=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    written = 0
    with partial.open("wb") as output:
        while written < total:
            start = written
            end = min(total - 1, start + CHUNK_BYTES - 1)
            expected = end - start + 1
            last_error: Exception | None = None
            for attempt in range(1, RETRIES + 1):
                req = urllib.request.Request(url, headers={
                    "User-Agent": UA,
                    "Accept": "video/mp4,*/*;q=0.8",
                    "Accept-Encoding": "identity",
                    "Range": f"bytes={start}-{end}",
                    "Referer": INSTANCE + "/",
                    "Origin": INSTANCE,
                })
                try:
                    with urllib.request.urlopen(req, timeout=180) as response:
                        if response.status != 206:
                            raise RuntimeError(f"HTTP {response.status}; expected 206")
                        got = parse_range(response.headers.get("Content-Range", ""))
                        if got != (start, end, total):
                            raise RuntimeError(f"Range mismatch: {got} vs {(start, end, total)}")
                        block = response.read(expected + 1)
                        if len(block) != expected:
                            raise RuntimeError(f"Short chunk {len(block)}; expected {expected}")
                        output.write(block)
                        output.flush()
                        digest.update(block)
                        written += len(block)
                        last_error = None
                        print(f"DOWNLOAD {written}/{total} bytes ({written * 100 / total:.1f}%)", flush=True)
                        break
                except Exception as exc:
                    last_error = exc
                    if attempt < RETRIES:
                        time.sleep(attempt * 2)
            if last_error is not None:
                raise RuntimeError(f"Range {start}-{end} failed: {last_error}")
    if written != total or partial.stat().st_size != total:
        raise RuntimeError("Final byte count mismatch")
    partial.replace(target)
    return {"bytes": total, "sha256": digest.hexdigest()}


def media_probe(path: Path) -> dict[str, Any]:
    run = subprocess.run([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration,size:stream=codec_type,codec_name,width,height,avg_frame_rate",
        "-of", "json", str(path),
    ], capture_output=True, text=True, timeout=90, check=False)
    if run.returncode:
        raise RuntimeError("ffprobe failed: " + run.stderr[-1000:])
    obj = json.loads(run.stdout)
    fmt = obj.get("format") or {}
    streams = obj.get("streams") or []
    duration = float(fmt.get("duration") or 0)
    if duration <= 0 or not any(x.get("codec_type") == "video" for x in streams):
        raise RuntimeError("Downloaded stream has no valid video duration/track")
    return {
        "duration_seconds": duration,
        "size_bytes": int(fmt.get("size") or path.stat().st_size),
        "streams": streams,
    }


def crop_hsv(hsv: np.ndarray, cx: float, half_width: float, top: float, bottom: float) -> np.ndarray:
    height, width = hsv.shape[:2]
    x0 = max(0, int(round(cx - half_width)))
    x1 = min(width, int(round(cx + half_width)))
    y0 = max(0, int(round(top)))
    y1 = min(height, int(round(bottom)))
    if x1 <= x0 or y1 <= y0:
        return hsv[0:0, 0:0]
    return hsv[y0:y1, x0:x1]


def identity_score(frame: np.ndarray, landmarks: list[Any]) -> float:
    """Appearance heuristic: pale/warm hair + dark clothing, with skin/green penalties.

    This is not biometric recognition and cannot prove character identity.
    The 0.55 threshold is a conservative candidate gate, not a claim of certainty.
    """
    visible = [
        point for point in landmarks
        if float(getattr(point, "visibility", 1.0)) >= 0.15
    ]
    if len(visible) < 8:
        return 0.0

    height, width = frame.shape[:2]
    points = np.array([[float(p.x) * width, float(p.y) * height] for p in landmarks], dtype=np.float32)
    vis = np.array([float(getattr(p, "visibility", 1.0)) for p in landmarks])
    if any(vis[index] < 0.15 for index in (11, 12, 23, 24)):
        return 0.0

    left_shoulder, right_shoulder = points[11], points[12]
    left_hip, right_hip = points[23], points[24]
    shoulder_center = (left_shoulder + right_shoulder) * 0.5
    hip_center = (left_hip + right_hip) * 0.5
    shoulder_width = float(np.linalg.norm(right_shoulder - left_shoulder))
    if shoulder_width < max(8.0, width * 0.012):
        return 0.0

    nose = points[0]
    left_ear, right_ear = points[7], points[8]
    if vis[0] >= 0.15:
        head_center = nose
    elif vis[7] >= 0.15 and vis[8] >= 0.15:
        head_center = (left_ear + right_ear) * 0.5
    else:
        head_center = shoulder_center - np.array([0.0, 0.82 * shoulder_width])

    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    head = crop_hsv(
        hsv, float(head_center[0]), 0.50 * shoulder_width,
        float(head_center[1] - 0.78 * shoulder_width),
        float(head_center[1] - 0.12 * shoulder_width),
    )
    torso = crop_hsv(
        hsv, float(shoulder_center[0]), 0.58 * shoulder_width,
        float(shoulder_center[1] + 0.06 * shoulder_width),
        float(hip_center[1] - 0.04 * shoulder_width),
    )

    if head.size:
        hue, sat, val = cv2.split(head)
        warm = (hue >= 7) & (hue <= 43) & (sat >= 18) & (val >= 75)
        pale = (sat <= 100) & (val >= 145)
        skin = (hue >= 0) & (hue <= 23) & (sat >= 45) & (val >= 80)
        hair_ratio = float(np.mean(warm | pale))
        skin_ratio = float(np.mean(skin))
    else:
        hair_ratio = skin_ratio = 0.0

    if torso.size:
        _, torso_sat, torso_val = cv2.split(torso)
        dark_ratio = float(np.mean((torso_val <= 105) & (torso_sat <= 190)))
    else:
        dark_ratio = 0.0

    # The lower clothing region is a weak negative cue only; it is never a label.
    knee_center = (points[25] + points[26]) * 0.5
    legs = crop_hsv(
        hsv, float(hip_center[0]), 0.42 * shoulder_width,
        float(hip_center[1]), float(max(hip_center[1] + 1, knee_center[1])),
    )
    if legs.size:
        leg_h, leg_s, leg_v = cv2.split(legs)
        green_ratio = float(np.mean((leg_h >= 25) & (leg_h <= 95) & (leg_s >= 45) & (leg_v >= 35)))
    else:
        green_ratio = 0.0

    hair_signal = max(0.0, hair_ratio - 0.45 * skin_ratio)
    hair_score = min(1.0, hair_signal / 0.20)
    torso_score = min(1.0, dark_ratio / 0.58)
    score = 0.84 * hair_score + 0.16 * torso_score
    score -= 0.30 * skin_ratio
    score -= 0.35 * green_ratio
    if dark_ratio < 0.28:
        score *= dark_ratio / 0.28
    visible_xy = points[[i for i, v in enumerate(vis) if v >= 0.15]]
    if len(visible_xy):
        box_area = (
            (visible_xy[:, 0].max() - visible_xy[:, 0].min())
            * (visible_xy[:, 1].max() - visible_xy[:, 1].min())
        ) / max(1.0, float(width * height))
        if box_area < 0.018:
            score *= box_area / 0.018
    return float(np.clip(score, 0.0, 1.0))


def choose_candidate(
    frame: np.ndarray,
    poses: list[list[Any]],
    previous_center: tuple[float, float] | None,
) -> tuple[list[Any] | None, float, tuple[float, float] | None, int]:
    options = []
    candidate_count = 0
    for landmarks in poses:
        if sum(float(getattr(p, "visibility", 1.0)) >= 0.15 for p in landmarks) < 8:
            continue
        if any(float(getattr(landmarks[i], "visibility", 1.0)) < 0.15 for i in (11, 12, 23, 24)):
            continue
        candidate_count += 1
        score = identity_score(frame, landmarks)
        center = (
            (float(landmarks[23].x) + float(landmarks[24].x)) * 0.5,
            (float(landmarks[23].y) + float(landmarks[24].y)) * 0.5,
        )
        continuity = 0.0 if previous_center is None else math.dist(center, previous_center)
        rank = score * 2.0 - continuity * 0.75
        options.append((rank, score, landmarks, center))
    if not options:
        return None, 0.0, None, candidate_count
    _, score, landmarks, center = max(options, key=lambda row: row[0])
    if score < IDENTITY_THRESHOLD:
        return None, score, None, candidate_count
    return landmarks, score, center, candidate_count


def relative_landmarks(landmarks: list[Any]) -> tuple[list[list[float]], float, list[float], list[float]]:
    points = np.array([[float(p.x), float(p.y), float(getattr(p, "z", 0.0))] for p in landmarks], dtype=np.float64)
    vis = np.array([float(getattr(p, "visibility", 1.0)) for p in landmarks], dtype=np.float64)
    hip = np.mean(points[[23, 24]], axis=0)
    shoulder = np.mean(points[[11, 12]], axis=0)
    scale = max(1e-5, float(np.linalg.norm(shoulder[:2] - hip[:2])))
    relative = (points - hip) / scale
    rows = [
        [
            round(float(relative[i, 0]), 5),
            round(float(relative[i, 1]), 5),
            round(float(relative[i, 2]), 5),
            round(float(vis[i]), 4),
        ]
        for i in range(len(landmarks))
    ]
    angle = math.degrees(math.atan2(
        float(points[12, 1] - points[11, 1]),
        float(points[12, 0] - points[11, 0]),
    ))
    return rows, scale, [round(float(hip[0]), 6), round(float(hip[1]), 6)], [round(float(shoulder[0]), 6), round(float(shoulder[1]), 6)]


def process_video(video_path: Path, model_path: Path, out: Path, media: dict[str, Any]) -> dict[str, Any]:
    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        raise RuntimeError("OpenCV could not open the downloaded MP4")
    source_fps = float(capture.get(cv2.CAP_PROP_FPS) or 0)
    total_source_frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    duration = float(media["duration_seconds"])
    if source_fps <= 0:
        raise RuntimeError("Source frame rate is unavailable")
    stride = max(1, int(round(source_fps / SAMPLE_FPS)))
    sampled_expected = int(round(duration * SAMPLE_FPS))
    total_blocks = int(math.ceil(sampled_expected / BLOCK_FRAMES))

    options = mp.tasks.vision.PoseLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(model_path)),
        running_mode=mp.tasks.vision.RunningMode.VIDEO,
        num_poses=4,
        min_pose_detection_confidence=0.50,
        min_pose_presence_confidence=0.50,
        min_tracking_confidence=0.50,
    )

    out.mkdir(parents=True, exist_ok=True)
    track_path = out / "pose_tracks.jsonl"
    track_path.write_text("", encoding="utf-8")
    blocks = []
    accepted_total = 0
    candidate_total = 0
    sampled_total = 0
    previous_center: tuple[float, float] | None = None
    block_rows: list[dict[str, Any]] = []
    block_candidates = 0
    block_accepted = 0
    block_index = 0
    block_start = 0.0
    block_expected = min(BLOCK_FRAMES, sampled_expected)

    def finish_block(index: int, start: float, expected: int, rows: list[dict[str, Any]], candidates: int, accepted: int) -> dict[str, Any]:
        rate = accepted / max(1, candidates)
        minimum = max(6, int(math.ceil(expected * 0.01)))
        passed = accepted >= minimum and rate >= IDENTITY_RATE_THRESHOLD
        if passed:
            with track_path.open("a", encoding="utf-8") as handle:
                for row in rows:
                    handle.write(json.dumps(row, separators=(",", ":")) + "\n")
        return {
            "block_index": index,
            "start_s": round(start, 3),
            "end_s": round(start + expected / SAMPLE_FPS, 3),
            "expected_frames": expected,
            "pose_candidate_frames": candidates,
            "identity_accepted_frames": accepted,
            "identity_rate_among_candidates": round(rate, 4),
            "minimum_accepted_frames": minimum,
            "status": "accepted" if passed else "rejected_by_appearance_gate",
            "accepted_pose_rows_written": len(rows) if passed else 0,
        }

    try:
        with mp.tasks.vision.PoseLandmarker.create_from_options(options) as landmarker:
            source_index = 0
            last_timestamp = -1
            while True:
                ok, frame = capture.read()
                if not ok:
                    break
                use_frame = (source_index % stride == 0)
                source_index += 1
                if not use_frame:
                    continue

                timestamp_ms = int(round(sampled_total * 1000 / SAMPLE_FPS))
                if timestamp_ms <= last_timestamp:
                    timestamp_ms = last_timestamp + 1
                last_timestamp = timestamp_ms
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                result = landmarker.detect_for_video(image, timestamp_ms)
                poses = result.pose_landmarks or []
                picked, score, center, pose_candidates = choose_candidate(frame, poses, previous_center)
                candidate_total += 1 if pose_candidates else 0
                block_candidates += 1 if pose_candidates else 0
                row = None
                if picked is not None:
                    relative, scale, hip_xy, shoulder_xy = relative_landmarks(picked)
                    row = {
                        "block": block_index,
                        "source_time_s": round(sampled_total / SAMPLE_FPS, 4),
                        "pose_detected": True,
                        "actor_identity_confidence": round(score, 4),
                        "actor_identity_verified": True,
                        "landmarks_body_relative": relative,
                        "hip_center_xy": hip_xy,
                        "shoulder_center_xy": shoulder_xy,
                        "torso_scale_image_fraction": round(scale, 6),
                    }
                    block_rows.append(row)
                    block_accepted += 1
                    accepted_total += 1
                    previous_center = center
                elif pose_candidates:
                    previous_center = None

                sampled_total += 1
                if sampled_total % BLOCK_FRAMES == 0:
                    blocks.append(finish_block(
                        block_index, block_start, block_expected,
                        block_rows, block_candidates, block_accepted
                    ))
                    block_index += 1
                    block_start = sampled_total / SAMPLE_FPS
                    remaining = sampled_expected - sampled_total
                    block_expected = min(BLOCK_FRAMES, max(0, remaining))
                    block_rows = []
                    block_candidates = 0
                    block_accepted = 0
                    previous_center = None
                    print(
                        f"BLOCK {block_index}/{total_blocks} "
                        f"accepted={blocks[-1]['identity_accepted_frames']} "
                        f"candidate_frames={blocks[-1]['pose_candidate_frames']} "
                        f"status={blocks[-1]['status']}",
                        flush=True,
                    )
                if sampled_total % 150 == 0:
                    print(f"POSE_PROGRESS {sampled_total}/{sampled_expected}", flush=True)

            if block_expected > 0 and sampled_total % BLOCK_FRAMES != 0:
                blocks.append(finish_block(
                    block_index, block_start, block_expected,
                    block_rows, block_candidates, block_accepted
                ))
    finally:
        capture.release()

    track_rows = sum(int(block["accepted_pose_rows_written"]) for block in blocks)
    accepted_blocks = sum(block["status"] == "accepted" for block in blocks)
    rejected_blocks = sum(block["status"] == "rejected_by_appearance_gate" for block in blocks)
    overall_rate = accepted_total / max(1, candidate_total)
    complete_duration = sampled_total >= int(sampled_expected * 0.98)
    status = (
        "complete_duration_pose_capture_passed"
        if complete_duration and len(blocks) == total_blocks and accepted_blocks > 0
        else "failed_incomplete_or_no_identity_accepted_blocks"
    )
    return {
        "status": status,
        "source_video_id": VIDEO_ID,
        "metadata_title": None,
        "source_duration_seconds": round(duration, 4),
        "source_fps": source_fps,
        "source_frames_reported": total_source_frames,
        "sampling_fps": SAMPLE_FPS,
        "sampled_frames_expected": sampled_expected,
        "sampled_frames_processed": sampled_total,
        "duration_coverage": round(sampled_total / max(1, sampled_expected), 5),
        "expected_15s_blocks": total_blocks,
        "processed_blocks": len(blocks),
        "accepted_blocks": accepted_blocks,
        "identity_rejected_blocks": rejected_blocks,
        "pose_candidate_frames": candidate_total,
        "appearance_accepted_frames": accepted_total,
        "identity_rate_among_pose_candidate_frames": round(overall_rate, 5),
        "accepted_pose_rows_written": track_rows,
        "appearance_score_threshold": IDENTITY_THRESHOLD,
        "block_identity_rate_threshold": IDENTITY_RATE_THRESHOLD,
        "appearance_gate_is_biometric_proof": False,
        "semantic_move_labels_created": False,
        "full_video_saved_in_artifact": False,
        "source_frames_saved_in_artifact": False,
        "raw_video_removed_after_processing": True,
        "blocks": blocks,
        "guardrails": [
            "A metadata title naming a soundtrack is not used as an identity decision.",
            "Only blocks passing the 0.55 appearance threshold and 20% accepted/candidate gate are written to pose_tracks.jsonl.",
            "Rejected blocks are excluded rather than relabeled as Wesker.",
            "Pose geometry is raw visual evidence, not a semantic attack/feint/jump label.",
            "This independent audit does not alter the private S08 controller or any production branch.",
        ],
    }


def main() -> int:
    global VIDEO_ID
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--video-id", choices=tuple(SOURCE_TITLE_HINTS), default=VIDEO_ID)
    parser.add_argument("--video-out", type=Path, default=None)
    args = parser.parse_args()
    VIDEO_ID = args.video_id
    out = args.output_dir.resolve()
    video = (args.video_out or Path(f"/tmp/wesker-source-{VIDEO_ID}.mp4")).resolve()
    out.mkdir(parents=True, exist_ok=True)

    report: dict[str, Any] = {
        "source_video_id": VIDEO_ID,
        "invidious_instance": INSTANCE,
        "full_video_retention": "ephemeral-only; deleted after processing",
        "status": "started",
    }
    try:
        metadata, metadata_instance = get_metadata_with_fallback(VIDEO_ID)
        report["metadata_instance"] = metadata_instance
        title = metadata.get("title")
        required_title_hint = SOURCE_TITLE_HINTS[VIDEO_ID]
        if required_title_hint and required_title_hint not in str(title or "").lower():
            raise RuntimeError(
                f"Source title does not match the expected Wesker reference: {title!r}"
            )
        duration_metadata = int(metadata.get("lengthSeconds") or 0)
        if duration_metadata <= 0:
            raise RuntimeError("Video duration missing from metadata")
        fmt = select_video_format(metadata)
        report["metadata"] = {
            "video_id": metadata.get("videoId"),
            "title": title,
            "duration_seconds": duration_metadata,
            "selected_itag": str(fmt["itag"]),
            "resolution": fmt.get("resolution") or fmt.get("qualityLabel"),
            "fps": fmt.get("fps"),
            "bitrate": fmt.get("bitrate"),
        }
        url = media_url(fmt["itag"])
        total_bytes, probe = probe_stream(url)
        report["range_probe"] = probe
        report["expected_stream_bytes"] = total_bytes
        downloaded = download_complete(url, total_bytes, video)
        report["download"] = downloaded
        media = media_probe(video)
        report["media_probe"] = media
        coverage = media["duration_seconds"] / duration_metadata
        report["duration_coverage_vs_metadata"] = round(coverage, 5)
        if coverage < 0.98 or media["size_bytes"] != total_bytes:
            raise RuntimeError("Downloaded stream failed duration/size verification")
        report.update(process_video(video, args.model, out, media))
        report["metadata_title"] = title
        report["status"] = report["status"]
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = type(exc).__name__ + ": " + str(exc)[:2000]
    finally:
        video.unlink(missing_ok=True)
        video.with_suffix(video.suffix + ".part").unlink(missing_ok=True)

    (out / "summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({
        "status": report.get("status"),
        "source_video_id": VIDEO_ID,
        "metadata": report.get("metadata"),
        "duration_coverage": report.get("duration_coverage"),
        "expected_blocks": report.get("expected_15s_blocks"),
        "processed_blocks": report.get("processed_blocks"),
        "accepted_blocks": report.get("accepted_blocks"),
        "rejected_blocks": report.get("identity_rejected_blocks"),
        "accepted_pose_rows": report.get("accepted_pose_rows_written"),
        "error": report.get("error"),
    }, indent=2), flush=True)
    return 0 if report.get("status") == "complete_duration_pose_capture_passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
