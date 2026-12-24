#!/usr/bin/env python3
"""Capture targeted Wesker melee and Chapter 6-3 references.

All processing is ephemeral and numeric-only. Mixed compilations and boss
walkthroughs remain subject to the unchanged 0.55 appearance threshold and
per-15-second-block identity acceptance threshold.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import wesker_source_pose_audit as audit

SOURCES = (
    ("mercenaries-melee-compilation", "S8xVILc31i4", ""),
    ("chapter-6-3-fight-guide", "7biZHu3cGV4", "wesker"),
    ("chapter-6-3-full-walkthrough", "AVCRhrd4LKE", "wesker"),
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
    video = Path(f"/tmp/wesker-targeted-{video_id}.mp4")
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
            raise RuntimeError(
                f"Title hint mismatch: required {title_hint!r}, got {title!r}"
            )
        duration_metadata = int(metadata.get("lengthSeconds") or 0)
        if duration_metadata <= 0:
            raise RuntimeError("Video duration missing")
        fmt = audit.select_video_format(metadata)
        total, probe = audit.probe_stream(audit.media_url(fmt["itag"]))
        downloaded = audit.download_complete(audit.media_url(fmt["itag"]), total, video)
        media = audit.media_probe(video)
        duration_coverage = media["duration_seconds"] / duration_metadata
        if duration_coverage < 0.98 or media["size_bytes"] != total:
            raise RuntimeError("Full source download failed byte/duration verification")
        capture = audit.process_video(
            video, pose_model, object_model, out, media, max_crop_boxes=2
        )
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
    quality = result.get("pose_quality") or {}
    print(json.dumps({
        "source": label,
        "video_id": video_id,
        "title": (result.get("metadata") or {}).get("title"),
        "status": result.get("status"),
        "duration_coverage": result.get("duration_coverage"),
        "accepted_blocks": result.get("accepted_blocks"),
        "expected_blocks": result.get("expected_15s_blocks"),
        "pose_rows": result.get("accepted_pose_rows_written"),
        "arm_rows_ge_035": (quality.get("arms") or {}).get("rows_ge_035"),
        "leg_rows_ge_035": (quality.get("legs") or {}).get("rows_ge_035"),
        "camera_velocity_coverage": quality.get("camera_compensated_velocity_coverage"),
        "box_context_coverage": quality.get("nearest_other_actor_coverage"),
        "crop_pose_candidates": (result.get("crop_pose_refinement") or {}).get("pose_candidates_returned"),
        "crop_identity_accepted_rows": (result.get("crop_pose_refinement") or {}).get("identity_gate_accepted_crop_rows"),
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
    records = []
    failures = 0
    for label, video_id, hint in SOURCES:
        print(f"=== TARGETED WESKER SOURCE {label} ({video_id}) ===", flush=True)
        record = process_source(
            label, video_id, hint, args.output_dir, args.pose_model, args.object_model
        )
        records.append(record)
        if record.get("status") != "complete_duration_pose_capture_passed":
            failures = 1
    report = {
        "schema_version": 1,
        "purpose": "targeted Wesker melee and Chapter 6-3 full-video capture; numeric pose geometry only",
        "sources": [
            {
                "video_id": r["source_video_id"],
                "title": (r.get("metadata") or {}).get("title"),
                "status": r.get("status"),
                "duration_coverage": r.get("duration_coverage"),
                "accepted_blocks": r.get("accepted_blocks"),
                "expected_blocks": r.get("expected_15s_blocks"),
                "pose_rows": r.get("accepted_pose_rows_written"),
                "pose_quality": r.get("pose_quality"),
                "crop_pose_refinement": r.get("crop_pose_refinement"),
                "error": r.get("error"),
            }
            for r in records
        ],
        "raw_videos_uploaded": False,
        "raw_frames_uploaded": False,
        "wesker_appearance_threshold": audit.IDENTITY_THRESHOLD,
        "block_identity_threshold": audit.IDENTITY_RATE_THRESHOLD,
        "semantic_move_labels_created": False,
        "controller_identity_inputs_added": False,
    }
    (args.output_dir / "targeted-summary.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    return failures


if __name__ == "__main__":
    raise SystemExit(main())
