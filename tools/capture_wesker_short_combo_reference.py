#!/usr/bin/env python3
"""Capture one short Wesker melee-combo reference (numeric-only, ephemeral).

This source is a close-combat encounter viewed from the opponent's side.
Only frames/15-second blocks that pass the unchanged Wesker appearance gate
are exported as anonymous body-relative numeric pose tracks.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import wesker_source_pose_audit as audit

VIDEO_ID = "LZ78DIP4HiY"
LABEL = "lost-in-nightmares-wesker-combo"


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--pose-model", type=Path, required=True)
    parser.add_argument("--object-model", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()

    if not args.pose_model.is_file() or not args.object_model.is_file():
        raise RuntimeError("Pose or object detector model is missing")

    audit.VIDEO_ID = VIDEO_ID
    output = args.output_dir / LABEL
    output.mkdir(parents=True, exist_ok=True)
    video = Path(f"/tmp/wesker-short-{VIDEO_ID}.mp4")
    video.unlink(missing_ok=True)
    video.with_suffix(video.suffix + ".part").unlink(missing_ok=True)

    result: dict[str, Any] = {
        "source_video_id": VIDEO_ID,
        "source_label": LABEL,
        "purpose": "short Wesker melee-combo reference",
        "raw_media_retention": "ephemeral_only_deleted_after_processing",
    }
    try:
        metadata, instance = audit.get_metadata_with_fallback(VIDEO_ID)
        duration = int(metadata.get("lengthSeconds") or 0)
        if duration <= 0 or duration > 120:
            raise RuntimeError(f"Unexpected short-reference duration: {duration}")

        fmt = audit.select_video_format(metadata)
        stream_bytes, range_probe = audit.probe_stream(audit.media_url(fmt["itag"]))
        download = audit.download_complete(audit.media_url(fmt["itag"]), stream_bytes, video)
        media = audit.media_probe(video)
        coverage = media["duration_seconds"] / duration
        if media["size_bytes"] != stream_bytes or coverage < 0.98:
            raise RuntimeError("Full short-video byte/duration verification failed")

        capture = audit.process_video(
            video, args.pose_model, args.object_model, output, media, max_crop_boxes=2
        )
        result.update({
            "metadata_instance": instance,
            "metadata": {
                "video_id": metadata.get("videoId"),
                "title": metadata.get("title"),
                "duration_seconds": duration,
                "resolution": fmt.get("resolution") or fmt.get("qualityLabel"),
                "fps": fmt.get("fps"),
                "itag": str(fmt.get("itag")),
            },
            "range_probe": range_probe,
            "download": download,
            "media_probe": media,
            "duration_coverage_vs_metadata": round(coverage, 5),
            **capture,
        })
        result["status"] = capture.get("status")
    except Exception as exc:
        result["status"] = "failed"
        result["error"] = f"{type(exc).__name__}: {str(exc)[:2000]}"
    finally:
        video.unlink(missing_ok=True)
        video.with_suffix(video.suffix + ".part").unlink(missing_ok=True)

    (output / "summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    quality = result.get("pose_quality") or {}
    print(json.dumps({
        "video_id": VIDEO_ID,
        "title": (result.get("metadata") or {}).get("title"),
        "status": result.get("status"),
        "accepted_blocks": result.get("accepted_blocks"),
        "expected_blocks": result.get("expected_15s_blocks"),
        "pose_rows": result.get("accepted_pose_rows_written"),
        "arms_ge_035": (quality.get("arms") or {}).get("rows_ge_035"),
        "legs_ge_035": (quality.get("legs") or {}).get("rows_ge_035"),
        "feet_ge_035": (quality.get("feet") or {}).get("rows_ge_035"),
        "camera_velocity_coverage": quality.get("camera_compensated_velocity_coverage"),
        "box_context_coverage": quality.get("nearest_other_actor_coverage"),
        "crop": result.get("crop_pose_refinement"),
        "blocks": result.get("blocks"),
        "error": result.get("error"),
    }, indent=2), flush=True)

    report = {
        "schema_version": 1,
        "purpose": "one short Wesker melee-combo capture",
        "source_video_id": VIDEO_ID,
        "title": (result.get("metadata") or {}).get("title"),
        "status": result.get("status"),
        "accepted_blocks": result.get("accepted_blocks"),
        "expected_blocks": result.get("expected_15s_blocks"),
        "pose_rows": result.get("accepted_pose_rows_written"),
        "pose_quality": result.get("pose_quality"),
        "crop_pose_refinement": result.get("crop_pose_refinement"),
        "blocks": result.get("blocks"),
        "appearance_threshold": audit.IDENTITY_THRESHOLD,
        "block_acceptance_threshold": audit.IDENTITY_RATE_THRESHOLD,
        "raw_video_uploaded": False,
        "raw_frames_uploaded": False,
        "semantic_move_labels_created": False,
        "controller_identity_inputs_added": False,
        "error": result.get("error"),
    }
    (args.output_dir / "short-reference-summary.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    return 0 if result.get("status") == "complete_duration_pose_capture_passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
