#!/usr/bin/env python3
"""Capture supplemental Wesker references with the maintained numeric-only pipeline.

# Source audit revision: execute the newly added supplemental capture workflow.

The helper runs only on an ephemeral runner. Full MP4s are deleted after each
source; artifacts contain numeric pose tracks and summaries only.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

import wesker_source_pose_audit as audit

SOURCES = (
    ("melee-hq", "1cI-5hFX5vs", "wesker"),
    ("boss-fight", "u6navhBUmyM", "wesker"),
    ("user-montage", "h22QPSrEU2w", ""),
)


def process_source(
    label: str,
    video_id: str,
    title_hint: str,
    output_root: Path,
    pose_model: Path,
    object_model: Path,
) -> dict[str, Any]:
    audit.VIDEO_ID = video_id
    out = output_root / label
    out.mkdir(parents=True, exist_ok=True)
    video = Path(f"/tmp/wesker-supplemental-{video_id}.mp4")
    video.unlink(missing_ok=True)
    video.with_suffix(video.suffix + ".part").unlink(missing_ok=True)
    result: dict[str, Any] = {
        "source_label": label,
        "source_video_id": video_id,
        "status": "started",
        "raw_video_retention": "ephemeral_only_deleted_after_processing",
    }
    try:
        metadata, instance = audit.get_metadata_with_fallback(video_id)
        title = str(metadata.get("title") or "")
        if title_hint and title_hint.lower() not in title.lower():
            raise RuntimeError(f"Title hint mismatch: required {title_hint!r}, got {title!r}")
        duration_metadata = int(metadata.get("lengthSeconds") or 0)
        if duration_metadata <= 0:
            raise RuntimeError("Video duration missing")
        fmt = audit.select_video_format(metadata)
        total, probe = audit.probe_stream(audit.media_url(fmt["itag"]))
        downloaded = audit.download_complete(
            audit.media_url(fmt["itag"]), total, video
        )
        media = audit.media_probe(video)
        duration_coverage = media["duration_seconds"] / duration_metadata
        if duration_coverage < 0.98 or media["size_bytes"] != total:
            raise RuntimeError("Full source download failed byte/duration verification")
        capture = audit.process_video(
            video, pose_model, object_model, out, media, max_crop_boxes=2
        )
        capture["metadata_title"] = title
        result.update({
            "metadata_instance": instance,
            "metadata": {
                "video_id": metadata.get("videoId"),
                "title": title,
                "duration_seconds": duration_metadata,
                "selected_itag": str(fmt["itag"]),
                "resolution": fmt.get("resolution") or fmt.get("qualityLabel"),
                "fps": fmt.get("fps"),
                "bitrate": fmt.get("bitrate"),
            },
            "range_probe": probe,
            "download": downloaded,
            "media_probe": media,
            "duration_coverage_vs_metadata": round(duration_coverage, 5),
            **capture,
        })
        result["status"] = capture.get("status")
    except Exception as exc:
        result["status"] = "failed"
        result["error"] = f"{type(exc).__name__}: {str(exc)[:2000]}"
    finally:
        video.unlink(missing_ok=True)
        video.with_suffix(video.suffix + ".part").unlink(missing_ok=True)
    (out / "summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({
        "source": label,
        "video_id": video_id,
        "status": result.get("status"),
        "title": (result.get("metadata") or {}).get("title"),
        "duration_coverage": result.get("duration_coverage"),
        "accepted_blocks": result.get("accepted_blocks"),
        "expected_blocks": result.get("expected_15s_blocks"),
        "accepted_pose_rows": result.get("accepted_pose_rows_written"),
        "crop": result.get("crop_pose_refinement"),
        "camera_velocity_coverage": (result.get("pose_quality") or {}).get("camera_compensated_velocity_coverage"),
        "nearest_other_actor_coverage": (result.get("pose_quality") or {}).get("nearest_other_actor_coverage"),
        "error": result.get("error"),
    }, indent=2), flush=True)
    return result


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--pose-model", type=Path, required=True)
    parser.add_argument("--object-model", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    if not args.pose_model.is_file() or not args.object_model.is_file():
        raise RuntimeError("A required pose/object model file is missing")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    results = []
    failed = 0
    for label, video_id, hint in SOURCES:
        print(f"=== SUPPLEMENTAL SOURCE {label} ({video_id}) ===", flush=True)
        record = process_source(
            label, video_id, hint, args.output_dir, args.pose_model, args.object_model
        )
        results.append(record)
        if record.get("status") != "complete_duration_pose_capture_passed":
            failed = 1
    report = {
        "schema_version": 1,
        "purpose": "supplemental Wesker-specific movement capture; 15 FPS, 15-second blocks; numeric-only",
        "sources": [
            {
                "video_id": x["source_video_id"],
                "title": (x.get("metadata") or {}).get("title"),
                "status": x.get("status"),
                "duration_coverage": x.get("duration_coverage"),
                "accepted_blocks": x.get("accepted_blocks"),
                "pose_rows": x.get("accepted_pose_rows_written"),
                "pose_quality": x.get("pose_quality"),
                "crop_pose_refinement": x.get("crop_pose_refinement"),
                "error": x.get("error"),
            } for x in results
        ],
        "raw_videos_uploaded": False,
        "raw_frames_uploaded": False,
        "wesker_appearance_threshold": audit.IDENTITY_THRESHOLD,
        "block_identity_threshold": audit.IDENTITY_RATE_THRESHOLD,
        "semantic_move_labels_created": False,
        "controller_identity_inputs_added": False,
    }
    (args.output_dir / "supplemental-summary.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    return failed


if __name__ == "__main__":
    raise SystemExit(main())
