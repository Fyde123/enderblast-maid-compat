#!/usr/bin/env python3
"""Capture only the explicit player-Wesker melee segment from a long source.

The source title is generic, so no title-based identity hint is used. The
04:29-05:51 window is taken from the video's published chapter timeline and
still goes through the same 0.55 appearance and per-block identity gates.
Only the short extracted segment is stored ephemerally; no full source video,
raw frames or character labels are uploaded.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import wesker_source_pose_audit as audit

VIDEO_ID = "F3fLQSVtlL0"
CLIP_START_SECONDS = 269.0
CLIP_DURATION_SECONDS = 82.0
CLIP_LABEL = "combat-animations-player-wesker-melee-0429-0551"


def extract_remote_segment(stream_url: str, instance: str, target: Path) -> dict[str, Any]:
    headers = (
        f"User-Agent: {audit.UA}\r\n"
        "Accept: video/mp4,*/*;q=0.8\r\n"
        "Accept-Encoding: identity\r\n"
        f"Referer: {instance.rstrip('/')}/\r\n"
        f"Origin: {instance.rstrip('/')}\r\n"
    )
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "warning", "-y",
        "-ss", str(CLIP_START_SECONDS),
        "-headers", headers,
        "-i", stream_url,
        "-t", str(CLIP_DURATION_SECONDS),
        "-map", "0:v:0", "-an",
        "-vf", "fps=30",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
        "-pix_fmt", "yuv420p",
        "-t", str(CLIP_DURATION_SECONDS),
        "-movflags", "+faststart",
        str(target),
    ]
    run = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=900,
        check=False,
    )
    if run.returncode != 0:
        raise RuntimeError(
            "FFmpeg remote-range segment extraction failed: "
            + run.stderr[-4000:]
        )
    media = audit.media_probe(target)
    duration = float(media["duration_seconds"])
    if not 81.5 <= duration <= 82.5:
        raise RuntimeError(
            f"Re-encoded clip duration {duration:.3f}s does not match requested 82s window"
        )
    return {
        "requested_start_seconds": CLIP_START_SECONDS,
        "requested_duration_seconds": CLIP_DURATION_SECONDS,
        "extracted_duration_seconds": duration,
        "extracted_bytes": target.stat().st_size,
        "source_full_stream_bytes": None,
        "full_video_downloaded": False,
        "extraction": "ffmpeg HTTP range seek; video-only H.264 transcode at 30 FPS to trim exact window",
        "media_probe": media,
    }


def add_source_time_offset(track_path: Path) -> int:
    count = 0
    temporary = track_path.with_suffix(".offset.tmp")
    with track_path.open(encoding="utf-8") as source, temporary.open("w", encoding="utf-8") as target:
        for line in source:
            if not line.strip():
                continue
            row = json.loads(line)
            relative_time = float(row.get("source_time_s", 0.0))
            row["clip_relative_time_s"] = round(relative_time, 5)
            row["source_time_s"] = round(
                CLIP_START_SECONDS + relative_time, 5
            )
            row["source_clip_label"] = CLIP_LABEL
            target.write(json.dumps(row, separators=(",", ":")) + "\n")
            count += 1
    temporary.replace(track_path)
    return count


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
    output = args.output_dir / CLIP_LABEL
    output.mkdir(parents=True, exist_ok=True)
    video = Path(f"/tmp/wesker-window-{VIDEO_ID}.mp4")
    video.unlink(missing_ok=True)

    result: dict[str, Any] = {
        "source_video_id": VIDEO_ID,
        "source_clip_label": CLIP_LABEL,
        "status": "started",
        "identity_threshold": audit.IDENTITY_THRESHOLD,
        "block_identity_threshold": audit.IDENTITY_RATE_THRESHOLD,
    }
    try:
        metadata, instance = audit.get_metadata_with_fallback(VIDEO_ID)
        fmt = audit.select_video_format(metadata)
        stream_url = audit.media_url(fmt["itag"])
        total_bytes, range_probe = audit.probe_stream(stream_url)

        segment_info = extract_remote_segment(stream_url, instance, video)
        media = segment_info["media_probe"]
        capture = audit.process_video(
            video, args.pose_model, args.object_model, output, media,
            max_crop_boxes=2,
        )
        pose_track_path = output / "pose_tracks.jsonl"
        if not pose_track_path.is_file():
            raise RuntimeError("Pose-track output is missing")
        offset_rows = add_source_time_offset(pose_track_path)

        for block in capture.get("blocks", []):
            block["clip_relative_start_s"] = block.get("start_s")
            block["clip_relative_end_s"] = block.get("end_s")
            block["start_s"] = round(
                CLIP_START_SECONDS + float(block.get("start_s", 0.0)), 5
            )
            block["end_s"] = round(
                CLIP_START_SECONDS + float(block.get("end_s", 0.0)), 5
            )

        result.update({
            "metadata": {
                "video_id": metadata.get("videoId"),
                "title": metadata.get("title"),
                "duration_seconds": metadata.get("lengthSeconds"),
                "selected_resolution": fmt.get("resolution") or fmt.get("qualityLabel"),
                "selected_fps": fmt.get("fps"),
                "itag": str(fmt.get("itag")),
            },
            "metadata_instance": instance,
            "stream_range_probe": range_probe,
            "stream_total_bytes_not_downloaded": total_bytes,
            "segment_extraction": segment_info,
            "pose_rows_with_original_source_times": offset_rows,
            **capture,
        })
        result["status"] = capture.get("status")
    except Exception as exc:
        result["status"] = "failed"
        result["error"] = f"{type(exc).__name__}: {str(exc)[:3000]}"
    finally:
        video.unlink(missing_ok=True)
        video.with_suffix(video.suffix + ".part").unlink(missing_ok=True)

    (output / "summary.json").write_text(
        json.dumps(result, indent=2), encoding="utf-8"
    )
    quality = result.get("pose_quality") or {}
    print(json.dumps({
        "source_video_id": VIDEO_ID,
        "clip": CLIP_LABEL,
        "status": result.get("status"),
        "accepted_blocks": result.get("accepted_blocks"),
        "expected_blocks": result.get("expected_15s_blocks"),
        "pose_rows": result.get("accepted_pose_rows_written"),
        "arms_ge_035": (quality.get("arms") or {}).get("rows_ge_035"),
        "legs_ge_035": (quality.get("legs") or {}).get("rows_ge_035"),
        "feet_ge_035": (quality.get("feet") or {}).get("rows_ge_035"),
        "camera_velocity_coverage": quality.get("camera_compensated_velocity_coverage"),
        "box_context_coverage": quality.get("nearest_other_actor_coverage"),
        "crop_pose_refinement": result.get("crop_pose_refinement"),
        "blocks": result.get("blocks"),
        "error": result.get("error"),
    }, indent=2), flush=True)

    aggregate = {
        "schema_version": 1,
        "purpose": "published player-Wesker melee chapter window only",
        "source_video_id": VIDEO_ID,
        "source_title": (result.get("metadata") or {}).get("title"),
        "source_clip_label": CLIP_LABEL,
        "status": result.get("status"),
        "clip_start_seconds": CLIP_START_SECONDS,
        "clip_duration_seconds": CLIP_DURATION_SECONDS,
        "pose_rows": result.get("accepted_pose_rows_written"),
        "pose_quality": result.get("pose_quality"),
        "crop_pose_refinement": result.get("crop_pose_refinement"),
        "blocks": result.get("blocks"),
        "identity_threshold": audit.IDENTITY_THRESHOLD,
        "block_identity_threshold": audit.IDENTITY_RATE_THRESHOLD,
        "raw_full_video_downloaded": False,
        "raw_segment_uploaded": False,
        "raw_frames_uploaded": False,
        "semantic_move_labels_created": False,
        "controller_identity_inputs_added": False,
        "error": result.get("error"),
    }
    (args.output_dir / "player-wesker-window-summary.json").write_text(
        json.dumps(aggregate, indent=2), encoding="utf-8"
    )
    return 0 if result.get("status") == "complete_duration_pose_capture_passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
