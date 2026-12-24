#!/usr/bin/env python3
"""Capture selected player-Wesker combat-move chapters from one long compilation.

Only four documented timeline windows are fetched using HTTP range-seek. The
full source video is never downloaded. Each extracted short segment is
re-encoded locally, sampled at 15 FPS by the existing pose audit, then deleted.
Only anonymous numeric pose tracks and per-window quality summaries survive.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import wesker_source_pose_audit as audit

VIDEO_ID = "7S4Jkuqqr3U"
WINDOWS = (
    # Published chapter labels from the uploader's description.
    ("dodge_move", 810.0, 38.0, "Dodge Move"),
    ("mercenaries_melee", 1106.0, 108.0, "The Mercenaries - Melee Move"),
    ("phantom_move", 1214.0, 43.0, "The Mercenaries - Phantom Move"),
    ("break_free", 1257.0, 126.0, "The Mercenaries - Break Free"),
)


def extract_window(stream_url: str, instance: str, start: float,
                   duration: float, target: Path) -> dict[str, Any]:
    headers = (
        f"User-Agent: {audit.UA}\r\n"
        "Accept: video/mp4,*/*;q=0.8\r\n"
        "Accept-Encoding: identity\r\n"
        f"Referer: {instance.rstrip('/')}/\r\n"
        f"Origin: {instance.rstrip('/')}\r\n"
    )
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "warning", "-y",
        "-ss", str(start),
        "-headers", headers,
        "-i", stream_url,
        "-t", str(duration),
        "-map", "0:v:0", "-an",
        "-vf", "fps=30",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
        "-pix_fmt", "yuv420p",
        "-t", str(duration),
        "-movflags", "+faststart",
        str(target),
    ]
    run = subprocess.run(command, capture_output=True, text=True,
                         timeout=1200, check=False)
    if run.returncode != 0:
        raise RuntimeError(
            "FFmpeg range-seek extraction failed: " + run.stderr[-3500:]
        )
    media = audit.media_probe(target)
    actual = float(media["duration_seconds"])
    lower, upper = duration - 0.5, duration + 0.5
    if not lower <= actual <= upper:
        raise RuntimeError(
            f"Window {start:.2f}+{duration:.2f}s extracted as {actual:.3f}s"
        )
    return {
        "requested_source_start_s": start,
        "requested_duration_s": duration,
        "actual_duration_s": actual,
        "actual_bytes": target.stat().st_size,
        "method": "HTTP range seek + temporary H.264 30-FPS exact-window transcode",
        "full_source_video_downloaded": False,
        "media_probe": media,
    }


def offset_track_times(track_path: Path, source_offset: float,
                       clip_label: str) -> int:
    temporary = track_path.with_suffix(".offset.tmp")
    count = 0
    with track_path.open(encoding="utf-8") as source, temporary.open(
        "w", encoding="utf-8"
    ) as output:
        for line in source:
            if not line.strip():
                continue
            row = json.loads(line)
            local_time = float(row.get("source_time_s", 0.0))
            row["clip_relative_time_s"] = round(local_time, 5)
            row["source_time_s"] = round(source_offset + local_time, 5)
            row["source_clip_label"] = clip_label
            output.write(json.dumps(row, separators=(",", ":")) + "\n")
            count += 1
    temporary.replace(track_path)
    return count


def process_window(video_url: str, instance: str, metadata: dict[str, Any],
                   fmt: dict[str, Any], pose_model: Path, object_model: Path,
                   out_root: Path, label: str, start: float,
                   duration: float, chapter: str) -> dict[str, Any]:
    output = out_root / label
    output.mkdir(parents=True, exist_ok=True)
    temp_video = Path(f"/tmp/wesker-moves-{VIDEO_ID}-{label}.mp4")
    temp_video.unlink(missing_ok=True)
    temp_video.with_suffix(temp_video.suffix + ".part").unlink(missing_ok=True)

    record: dict[str, Any] = {
        "source_video_id": VIDEO_ID,
        "source_clip_label": label,
        "chapter_label": chapter,
        "source_window_start_s": start,
        "source_window_end_s": start + duration,
        "status": "started",
        "raw_media_retention": "ephemeral_only_deleted_after_processing",
    }
    try:
        extraction = extract_window(video_url, instance, start, duration, temp_video)
        capture = audit.process_video(
            temp_video, pose_model, object_model, output,
            extraction["media_probe"], max_crop_boxes=2,
        )
        track_path = output / "pose_tracks.jsonl"
        if not track_path.is_file():
            raise RuntimeError("Missing numeric pose tracks")
        offset_rows = offset_track_times(track_path, start, label)

        for block in capture.get("blocks", []):
            block["clip_relative_start_s"] = block.get("start_s")
            block["clip_relative_end_s"] = block.get("end_s")
            block["start_s"] = round(start + float(block.get("start_s", 0.0)), 5)
            block["end_s"] = round(start + float(block.get("end_s", 0.0)), 5)

        record.update({
            "metadata_title": metadata.get("title"),
            "metadata_duration_seconds": metadata.get("lengthSeconds"),
            "metadata_resolution": fmt.get("resolution") or fmt.get("qualityLabel"),
            "metadata_fps": fmt.get("fps"),
            "extraction": extraction,
            "pose_rows_with_original_source_timestamps": offset_rows,
            **capture,
        })
        record["status"] = capture.get("status")
    except Exception as exc:
        record["status"] = "failed"
        record["error"] = f"{type(exc).__name__}: {str(exc)[:2500]}"
    finally:
        temp_video.unlink(missing_ok=True)
        temp_video.with_suffix(temp_video.suffix + ".part").unlink(missing_ok=True)

    (output / "summary.json").write_text(
        json.dumps(record, indent=2), encoding="utf-8"
    )
    quality = record.get("pose_quality") or {}
    summary = {
        "window": label,
        "chapter": chapter,
        "source_time": [start, start + duration],
        "status": record.get("status"),
        "accepted_blocks": record.get("accepted_blocks"),
        "expected_blocks": record.get("expected_15s_blocks"),
        "pose_rows": record.get("accepted_pose_rows_written"),
        "arms_ge_035": (quality.get("arms") or {}).get("rows_ge_035"),
        "legs_ge_035": (quality.get("legs") or {}).get("rows_ge_035"),
        "feet_ge_035": (quality.get("feet") or {}).get("rows_ge_035"),
        "camera_velocity_coverage": quality.get("camera_compensated_velocity_coverage"),
        "box_context_coverage": quality.get("nearest_other_actor_coverage"),
        "crop_pose_refinement": record.get("crop_pose_refinement"),
        "blocks": record.get("blocks"),
        "error": record.get("error"),
    }
    print(json.dumps(summary, indent=2), flush=True)
    return summary


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--pose-model", type=Path, required=True)
    parser.add_argument("--object-model", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    if not args.pose_model.is_file() or not args.object_model.is_file():
        raise RuntimeError("A required pose/object detector model is missing")

    audit.VIDEO_ID = VIDEO_ID
    metadata, instance = audit.get_metadata_with_fallback(VIDEO_ID)
    title = str(metadata.get("title") or "")
    if "wesker" not in title.lower():
        raise RuntimeError(f"Unexpected source title: {title!r}")
    duration = int(metadata.get("lengthSeconds") or 0)
    if duration < max(start + length for _, start, length, _ in WINDOWS):
        raise RuntimeError("Source does not cover every documented window")

    fmt = audit.select_video_format(metadata)
    if audit.quality_height(fmt) < 720:
        raise RuntimeError("The targeted combat reference requires 720p or higher")
    stream_url = audit.media_url(fmt["itag"])
    stream_bytes, range_probe = audit.probe_stream(stream_url)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    summaries = []
    for label, start, length, chapter in WINDOWS:
        print(
            f"=== WESKER WINDOW {label} {start:.2f}-{start+length:.2f}s ===",
            flush=True,
        )
        summary = process_window(
            stream_url, instance, metadata, fmt,
            args.pose_model, args.object_model, args.output_dir,
            label, start, length, chapter,
        )
        summaries.append(summary)

    aggregate = {
        "schema_version": 1,
        "purpose": "targeted player-Wesker dodge, melee, phantom and break-free windows",
        "source_video_id": VIDEO_ID,
        "source_title": title,
        "source_duration_seconds": duration,
        "stream_resolution": fmt.get("resolution") or fmt.get("qualityLabel"),
        "stream_fps": fmt.get("fps"),
        "stream_bytes_probed_not_downloaded": stream_bytes,
        "stream_range_probe": range_probe,
        "sampling_fps": audit.SAMPLE_FPS,
        "block_seconds": audit.BLOCK_SECONDS,
        "appearance_threshold": audit.IDENTITY_THRESHOLD,
        "block_acceptance_threshold": audit.IDENTITY_RATE_THRESHOLD,
        "windows": summaries,
        "raw_full_video_downloaded": False,
        "raw_windows_uploaded": False,
        "raw_frames_uploaded": False,
        "semantic_move_labels_created": False,
        "controller_identity_inputs_added": False,
    }
    (args.output_dir / "wesker-window-aggregate.json").write_text(
        json.dumps(aggregate, indent=2), encoding="utf-8"
    )
    return 0 if all(x["status"] == "complete_duration_pose_capture_passed"
                    for x in summaries) else 1


if __name__ == "__main__":
    raise SystemExit(main())
