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
from types import SimpleNamespace
from typing import Any

import cv2
import mediapipe as mp
import numpy as np

from wesker_anonymous_box_geometry import nearest_anonymous_box_observation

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
        arm_quality = min(float(getattr(landmarks[i], "visibility", 0.0))
                          for i in (11, 12, 13, 14, 15, 16))
        leg_quality = min(float(getattr(landmarks[i], "visibility", 0.0))
                          for i in (23, 24, 25, 26, 27, 28))
        quality_tiebreak = 0.01 * ((arm_quality + leg_quality) * 0.5)
        rank = score * 2.0 - continuity * 0.75 + quality_tiebreak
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




def joint_angle_deg(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> float | None:
    """Return a 2D joint angle only when all three landmarks are visible."""
    vectors = (a[:2] - b[:2], c[:2] - b[:2])
    denominator = float(np.linalg.norm(vectors[0]) * np.linalg.norm(vectors[1]))
    if denominator < 1e-8:
        return None
    cosine = float(np.clip(np.dot(vectors[0], vectors[1]) / denominator, -1.0, 1.0))
    return round(math.degrees(math.acos(cosine)), 2)


def structured_landmarks(landmarks: list[Any], relative: list[list[float]]) -> list[dict[str, Any]]:
    """Export numeric landmarks in a stable, tool-agnostic representation."""
    return [
        {
            "x": round(float(point.x), 6),
            "y": round(float(point.y), 6),
            "z": round(float(getattr(point, "z", 0.0)), 6),
            "visibility": round(float(getattr(point, "visibility", 1.0)), 4),
            "body_relative": [relative[index][0], relative[index][1]],
        }
        for index, point in enumerate(landmarks)
    ]


def nearest_other_actor_observation(
    poses: list[list[Any]],
    selected_subject: list[Any],
    subject_hip_pixels: np.ndarray,
    subject_torso_scale_pixels: float,
    width: int,
    height: int,
) -> dict[str, Any] | None:
    """Export the nearest other visible pose as anonymous relative geometry only."""
    if subject_torso_scale_pixels <= 1.0:
        return None
    candidates = []
    for landmarks in poses:
        if landmarks is selected_subject or len(landmarks) < 29:
            continue
        torso_visibility = min(
            float(getattr(landmarks[index], "visibility", 0.0))
            for index in (11, 12, 23, 24)
        )
        visible_count = sum(
            float(getattr(point, "visibility", 0.0)) >= 0.35
            for point in landmarks
        )
        if torso_visibility < 0.35 or visible_count < 10:
            continue
        other_hip = np.mean(
            np.asarray([
                [float(landmarks[23].x) * width, float(landmarks[23].y) * height],
                [float(landmarks[24].x) * width, float(landmarks[24].y) * height],
            ], dtype=np.float64),
            axis=0,
        )
        relative_x = float((other_hip[0] - subject_hip_pixels[0]) / subject_torso_scale_pixels)
        relative_y = float((other_hip[1] - subject_hip_pixels[1]) / subject_torso_scale_pixels)
        distance = math.hypot(relative_x, relative_y)
        other_shoulder = np.mean(
            np.asarray([
                [float(landmarks[11].x) * width, float(landmarks[11].y) * height],
                [float(landmarks[12].x) * width, float(landmarks[12].y) * height],
            ], dtype=np.float64),
            axis=0,
        )
        other_torso = max(1.0, float(np.linalg.norm(other_shoulder - other_hip)))
        scale_ratio = other_torso / subject_torso_scale_pixels
        if distance < 0.35 or distance > 8.0 or not 0.18 <= scale_ratio <= 3.5:
            continue
        # Confidence is deliberately visibility-based, not identity-based.
        confidence = min(
            torso_visibility,
            sum(float(getattr(landmarks[index], "visibility", 0.0))
                for index in (11, 12, 23, 24)) / 4.0,
        )
        candidates.append((distance, {
            "relative_x_body_lengths": round(relative_x, 5),
            "relative_y_body_lengths": round(relative_y, 5),
            "distance_body_lengths": round(distance, 5),
            "torso_scale_ratio": round(scale_ratio, 5),
            "visibility_confidence": round(confidence, 4),
            "observation_type": "nearest_other_pose",
            "identity_verified": False,
        }))
    if not candidates:
        return None
    return min(candidates, key=lambda item: item[0])[1]


def map_crop_landmarks_to_source(
    landmarks: list[Any],
    crop_box: tuple[int, int, int, int],
    frame_width: int,
    frame_height: int,
) -> list[Any]:
    """Map crop-normalized landmarks back to original-frame normalized space."""
    x0, y0, x1, y1 = crop_box
    crop_width = max(1, x1 - x0)
    crop_height = max(1, y1 - y0)
    mapped = []
    for point in landmarks:
        x = (x0 + float(point.x) * crop_width) / frame_width
        y = (y0 + float(point.y) * crop_height) / frame_height
        z = float(getattr(point, "z", 0.0)) * crop_width / frame_width
        values = {
            "x": min(1.0, max(0.0, x)),
            "y": min(1.0, max(0.0, y)),
            "z": z,
            "visibility": float(getattr(point, "visibility", 1.0)),
        }
        if hasattr(point, "presence"):
            values["presence"] = float(point.presence)
        mapped.append(SimpleNamespace(**values))
    return mapped


def refine_pose_candidates_from_boxes(
    frame: np.ndarray,
    detections: list[dict[str, Any]],
    crop_landmarker: Any,
    preferred_center: tuple[float, float] | None,
    max_boxes: int,
) -> tuple[list[list[Any]], int]:
    """Upscale anonymous person boxes and re-detect pose without class labels."""
    height, width = frame.shape[:2]
    candidates = []
    for detection in detections:
        box = detection.get("bbox_xyxy")
        if not box or len(box) != 4:
            continue
        x0, y0, x1, y1 = (float(value) for value in box)
        center_x, center_y = (x0 + x1) * 0.5, (y0 + y1) * 0.5
        score = float(detection.get("score", 0.0))
        if preferred_center is None:
            rank = -score
        else:
            rank = math.dist(
                (center_x / width, center_y / height), preferred_center
            ) - score * 0.03
        candidates.append((rank, x0, y0, x1, y1))
    candidates.sort(key=lambda item: item[0])

    refined: list[list[Any]] = []
    attempted = 0
    for _, bx0, by0, bx1, by1 in candidates[:max(1, max_boxes)]:
        box_width = max(1.0, bx1 - bx0)
        box_height = max(1.0, by1 - by0)
        margin_x = max(8.0, box_width * 0.16)
        margin_y = max(8.0, box_height * 0.12)
        x0 = max(0, int(math.floor(bx0 - margin_x)))
        y0 = max(0, int(math.floor(by0 - margin_y)))
        x1 = min(width, int(math.ceil(bx1 + margin_x)))
        y1 = min(height, int(math.ceil(by1 + margin_y)))
        if x1 - x0 < 24 or y1 - y0 < 48:
            continue
        crop = frame[y0:y1, x0:x1]
        if crop.size == 0:
            continue
        scale = min(4.0, max(1.0, 512.0 / max(crop.shape[0], crop.shape[1])))
        if scale > 1.0:
            crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        result = crop_landmarker.detect(image)
        attempted += 1
        for pose in result.pose_landmarks or []:
            mapped = map_crop_landmarks_to_source(pose, (x0, y0, x1, y1), width, height)
            if len(mapped) >= 33:
                refined.append(mapped)
    return refined, attempted


def subject_bbox_pixels(landmarks: list[Any], width: int, height: int) -> tuple[int, int, int, int]:
    """Bounding area used only to exclude the tracked subject from camera-flow features."""
    selected = [
        (float(point.x) * width, float(point.y) * height)
        for point in landmarks
        if float(getattr(point, "visibility", 1.0)) >= 0.35
    ]
    if len(selected) < 4:
        selected = [
            (float(landmarks[index].x) * width, float(landmarks[index].y) * height)
            for index in (11, 12, 23, 24)
        ]
    xy = np.asarray(selected, dtype=np.float32)
    x0, y0 = np.min(xy, axis=0)
    x1, y1 = np.max(xy, axis=0)
    pad_x = max(12.0, (x1 - x0) * 0.22)
    pad_y = max(12.0, (y1 - y0) * 0.16)
    return (
        max(0, int(x0 - pad_x)),
        max(0, int(y0 - pad_y)),
        min(width - 1, int(x1 + pad_x)),
        min(height - 1, int(y1 + pad_y)),
    )


def estimate_background_affine(
    previous_gray: np.ndarray | None,
    current_gray: np.ndarray,
    previous_subject_bbox: tuple[int, int, int, int] | None,
) -> tuple[np.ndarray | None, dict[str, Any]]:
    """Estimate frame-to-frame camera motion from background features, excluding the actor."""
    empty = {
        "method": "background_affine_ransac",
        "valid": False,
        "feature_count": 0,
        "inlier_count": 0,
        "inlier_ratio": 0.0,
        "median_reprojection_error_px": None,
        "affine_scale": None,
        "affine_rotation_deg": None,
    }
    if previous_gray is None or previous_gray.shape != current_gray.shape:
        return None, empty
    height, width = previous_gray.shape[:2]
    mask = np.full((height, width), 255, dtype=np.uint8)
    if previous_subject_bbox is not None:
        x0, y0, x1, y1 = previous_subject_bbox
        cv2.rectangle(mask, (x0, y0), (x1, y1), 0, thickness=-1)
    features = cv2.goodFeaturesToTrack(
        previous_gray,
        maxCorners=500,
        qualityLevel=0.012,
        minDistance=7,
        blockSize=7,
        mask=mask,
    )
    if features is None or len(features) < 12:
        return None, empty
    moved, status, _ = cv2.calcOpticalFlowPyrLK(
        previous_gray,
        current_gray,
        features,
        None,
        winSize=(21, 21),
        maxLevel=3,
        criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01),
    )
    if moved is None or status is None:
        return None, empty
    good = status.reshape(-1).astype(bool)
    old_points = features.reshape(-1, 2)[good]
    new_points = moved.reshape(-1, 2)[good]
    if len(old_points) < 12:
        empty["feature_count"] = int(len(old_points))
        return None, empty
    matrix, inlier_mask = cv2.estimateAffinePartial2D(
        old_points,
        new_points,
        method=cv2.RANSAC,
        ransacReprojThreshold=2.75,
        maxIters=2000,
        confidence=0.99,
        refineIters=10,
    )
    if matrix is None or inlier_mask is None:
        empty["feature_count"] = int(len(old_points))
        return None, empty
    inliers = inlier_mask.reshape(-1).astype(bool)
    inlier_count = int(np.count_nonzero(inliers))
    inlier_ratio = inlier_count / max(1, len(old_points))
    predicted = cv2.transform(old_points.reshape(-1, 1, 2), matrix).reshape(-1, 2)
    errors = np.linalg.norm(predicted[inliers] - new_points[inliers], axis=1) if inlier_count else np.array([])
    median_error = float(np.median(errors)) if len(errors) else None
    linear = matrix[:, :2]
    affine_scale = float(math.sqrt(abs(np.linalg.det(linear))))
    rotation = float(math.degrees(math.atan2(linear[1, 0], linear[0, 0])))
    quality = {
        "method": "background_affine_ransac",
        "valid": bool(
            inlier_count >= 10
            and inlier_ratio >= 0.35
            and median_error is not None
            and median_error <= 2.75
            and 0.75 <= affine_scale <= 1.30
            and abs(rotation) <= 20.0
        ),
        "feature_count": int(len(old_points)),
        "inlier_count": inlier_count,
        "inlier_ratio": round(inlier_ratio, 4),
        "median_reprojection_error_px": None if median_error is None else round(median_error, 3),
        "affine_scale": round(affine_scale, 5),
        "affine_rotation_deg": round(rotation, 3),
    }
    return (matrix if quality["valid"] else None), quality


def pose_quality_summary(track_path: Path, sampled_frames: int) -> dict[str, Any]:
    """Summarize independent visibility and camera-flow coverage without semantic labels."""
    index_groups = {
        "torso": (11, 12, 23, 24),
        "arms": (11, 12, 13, 14, 15, 16),
        "legs": (23, 24, 25, 26, 27, 28),
        "feet": (27, 28, 29, 30, 31, 32),
    }
    values: dict[str, list[float]] = {name: [] for name in index_groups}
    velocity_valid = 0
    rows = 0
    per_block: dict[str, dict[str, Any]] = {}
    with track_path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            landmarks = row.get("landmarks") or []
            if len(landmarks) < 33:
                continue
            rows += 1
            block = str(row.get("block", "unknown"))
            bucket = per_block.setdefault(block, {
                "pose_rows": 0,
                "camera_compensated_velocity_rows": 0,
                "arms_ge_035": 0,
                "legs_ge_035": 0,
            })
            bucket["pose_rows"] += 1
            if (row.get("camera_motion_compensation") or {}).get("valid") is True:
                velocity_valid += 1
                bucket["camera_compensated_velocity_rows"] += 1
            for name, indexes in index_groups.items():
                score = min(float(landmarks[i].get("visibility", 0.0)) for i in indexes)
                values[name].append(score)
                if score >= 0.35 and name in ("arms", "legs"):
                    bucket[name + "_ge_035"] += 1
    def group_report(scores: list[float]) -> dict[str, Any]:
        return {
            "median_min_joint_visibility": round(float(np.median(scores)), 4) if scores else None,
            "rows_ge_035": round(sum(value >= 0.35 for value in scores) / max(1, len(scores)), 4),
            "rows_ge_065": round(sum(value >= 0.65 for value in scores) / max(1, len(scores)), 4),
        }
    for bucket in per_block.values():
        count = max(1, int(bucket["pose_rows"]))
        bucket["arms_ge_035_rate"] = round(bucket["arms_ge_035"] / count, 4)
        bucket["legs_ge_035_rate"] = round(bucket["legs_ge_035"] / count, 4)
        bucket["camera_compensated_velocity_rate"] = round(
            bucket["camera_compensated_velocity_rows"] / count, 4
        )
    return {
        "accepted_pose_rows": rows,
        "pose_rows_per_sampled_frame": round(rows / max(1, sampled_frames), 4),
        "camera_compensated_velocity_rows": velocity_valid,
        "camera_compensated_velocity_coverage": round(velocity_valid / max(1, rows), 4),
        "torso": group_report(values["torso"]),
        "arms": group_report(values["arms"]),
        "legs": group_report(values["legs"]),
        "feet": group_report(values["feet"]),
        "per_block": per_block,
    }

def process_video(
    video_path: Path,
    model_path: Path,
    object_model_path: Path,
    out: Path,
    media: dict[str, Any],
    max_crop_boxes: int = 2,
) -> dict[str, Any]:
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
        # The appearance threshold below remains unchanged at 0.55.
        num_poses=8,
        min_pose_detection_confidence=0.35,
        min_pose_presence_confidence=0.35,
        min_tracking_confidence=0.35,
    )
    object_options = mp.tasks.vision.ObjectDetectorOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(object_model_path)),
        running_mode=mp.tasks.vision.RunningMode.VIDEO,
        score_threshold=0.50,
        max_results=20,
        category_allowlist=["person"],
    )
    crop_options = mp.tasks.vision.PoseLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(model_path)),
        running_mode=mp.tasks.vision.RunningMode.IMAGE,
        num_poses=1,
        min_pose_detection_confidence=0.35,
        min_pose_presence_confidence=0.35,
        min_tracking_confidence=0.35,
    )

    out.mkdir(parents=True, exist_ok=True)
    track_path = out / "pose_tracks.jsonl"
    track_path.write_text("", encoding="utf-8")
    blocks = []
    accepted_total = 0
    candidate_total = 0
    pose_instances_total = 0
    frames_with_multiple_poses = 0
    max_pose_instances_in_frame = 0
    object_detections_total = 0
    person_detections_total = 0
    frames_with_person_box = 0
    anonymous_box_context_rows = 0
    anonymous_pose_context_rows = 0
    crop_refinement_frames = 0
    crop_refinement_attempts = 0
    crop_pose_candidates_total = 0
    crop_identity_selected_rows = 0
    sampled_total = 0
    previous_center: tuple[float, float] | None = None
    previous_motion_gray: np.ndarray | None = None
    previous_motion_bbox: tuple[int, int, int, int] | None = None
    previous_hip_pixels: np.ndarray | None = None
    previous_pose_time: float | None = None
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
        with mp.tasks.vision.PoseLandmarker.create_from_options(options) as landmarker, \
                mp.tasks.vision.ObjectDetector.create_from_options(object_options) as object_detector, \
                mp.tasks.vision.PoseLandmarker.create_from_options(crop_options) as crop_landmarker:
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
                object_result = object_detector.detect_for_video(image, timestamp_ms)
                person_boxes: list[dict[str, Any]] = []
                for detection in object_result.detections or []:
                    object_detections_total += 1
                    categories = detection.categories or []
                    best_category = max(categories, key=lambda item: float(item.score), default=None)
                    if best_category is None or best_category.category_name != "person":
                        continue
                    box = detection.bounding_box
                    person_boxes.append({
                        "bbox_xyxy": [
                            float(box.origin_x),
                            float(box.origin_y),
                            float(box.origin_x + box.width),
                            float(box.origin_y + box.height),
                        ],
                        "score": float(best_category.score),
                    })
                    person_detections_total += 1
                if person_boxes:
                    frames_with_person_box += 1
                poses = result.pose_landmarks or []
                pose_instances_total += len(poses)
                if len(poses) >= 2:
                    frames_with_multiple_poses += 1
                max_pose_instances_in_frame = max(max_pose_instances_in_frame, len(poses))
                base_picked, _, _, _ = choose_candidate(frame, poses, previous_center)
                refine_needed = base_picked is None
                preferred_center = None
                if base_picked is not None:
                    preferred_center = (
                        (float(base_picked[23].x) + float(base_picked[24].x)) * 0.5,
                        (float(base_picked[23].y) + float(base_picked[24].y)) * 0.5,
                    )
                    base_arm_quality = min(
                        float(getattr(base_picked[i], "visibility", 0.0))
                        for i in (11, 12, 13, 14, 15, 16)
                    )
                    base_leg_quality = min(
                        float(getattr(base_picked[i], "visibility", 0.0))
                        for i in (23, 24, 25, 26, 27, 28)
                    )
                    refine_needed = base_arm_quality < 0.60 or base_leg_quality < 0.50
                crop_poses: list[list[Any]] = []
                if refine_needed and person_boxes:
                    crop_refinement_frames += 1
                    crop_poses, crop_attempted = refine_pose_candidates_from_boxes(
                        frame, person_boxes, crop_landmarker, preferred_center, max_crop_boxes
                    )
                    crop_refinement_attempts += crop_attempted
                    crop_pose_candidates_total += len(crop_poses)
                combined_poses = list(poses) + crop_poses
                picked, score, center, pose_candidates = choose_candidate(
                    frame, combined_poses, previous_center
                )
                if picked is not None and any(picked is candidate for candidate in crop_poses):
                    crop_identity_selected_rows += 1
                candidate_total += 1 if pose_candidates else 0
                block_candidates += 1 if pose_candidates else 0
                row = None
                if picked is not None:
                    relative, scale, hip_xy, shoulder_xy = relative_landmarks(picked)
                    height, width = frame.shape[:2]
                    pixel_points = np.array(
                        [[float(point.x) * width, float(point.y) * height]
                         for point in picked],
                        dtype=np.float64,
                    )
                    hip_pixels = np.mean(pixel_points[[23, 24]], axis=0)
                    shoulder_pixels = np.mean(pixel_points[[11, 12]], axis=0)
                    torso_scale_pixels = max(
                        1.0, float(np.linalg.norm(shoulder_pixels - hip_pixels))
                    )
                    source_time = sampled_total / SAMPLE_FPS
                    subject_bbox = subject_bbox_pixels(picked, width, height)
                    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                    affine, camera_quality = estimate_background_affine(
                        previous_motion_gray, gray, previous_motion_bbox
                    )
                    velocity = None
                    dt = (
                        source_time - previous_pose_time
                        if previous_pose_time is not None else None
                    )
                    if affine is not None and previous_hip_pixels is not None and dt is not None and 0.0 < dt <= 0.50:
                        previous_homogeneous = np.array(
                            [previous_hip_pixels[0], previous_hip_pixels[1], 1.0],
                            dtype=np.float64,
                        )
                        camera_predicted_hip = affine @ previous_homogeneous
                        actor_residual = hip_pixels - camera_predicted_hip
                        vx = float(actor_residual[0] / torso_scale_pixels / dt)
                        vy = float(actor_residual[1] / torso_scale_pixels / dt)
                        if math.isfinite(vx) and math.isfinite(vy) and math.hypot(vx, vy) <= 8.0:
                            velocity = {
                                "x_body_lengths_s": round(vx, 5),
                                "y_body_lengths_s": round(vy, 5),
                            }
                        else:
                            camera_quality["valid"] = False
                    elif dt is not None and dt > 0.50:
                        camera_quality["valid"] = False
                    joint_visibility_threshold = 0.35
                    def safe_angle(a: int, b: int, c: int) -> float | None:
                        if min(float(getattr(picked[i], "visibility", 1.0)) for i in (a, b, c)) < joint_visibility_threshold:
                            return None
                        return joint_angle_deg(pixel_points[a], pixel_points[b], pixel_points[c])
                    joint_angles = {
                        "left_elbow": safe_angle(11, 13, 15),
                        "right_elbow": safe_angle(12, 14, 16),
                        "left_knee": safe_angle(23, 25, 27),
                        "right_knee": safe_angle(24, 26, 28),
                    }
                    nearest_pose = nearest_other_actor_observation(
                        combined_poses, picked, hip_pixels, torso_scale_pixels, width, height
                    )
                    nearest_box = nearest_anonymous_box_observation(
                        person_boxes,
                        subject_bbox,
                        (float(hip_pixels[0]), float(hip_pixels[1])),
                        torso_scale_pixels,
                        width,
                        height,
                        score_threshold=0.50,
                    )
                    candidates = [
                        item for item in (nearest_pose, nearest_box)
                        if item is not None
                    ]
                    nearest_other_actor = min(
                        candidates,
                        key=lambda item: (
                            float(item["distance_body_lengths"]),
                            0 if item["observation_type"] == "nearest_other_pose" else 1,
                        ),
                    ) if candidates else None
                    if nearest_pose is not None:
                        anonymous_pose_context_rows += 1
                    if nearest_box is not None:
                        anonymous_box_context_rows += 1
                    shoulder_line = pixel_points[12] - pixel_points[11]
                    row = {
                        "block": block_index,
                        "source_time_s": round(source_time, 4),
                        "pose_detected": True,
                        "actor_identity_confidence": round(score, 4),
                        "actor_identity_verified": True,
                        "landmarks_body_relative": relative,
                        "landmarks": structured_landmarks(picked, relative),
                        "hip_center_xy": hip_xy,
                        "shoulder_center_xy": shoulder_xy,
                        "track_center_xy": hip_xy,
                        "torso_scale_image_fraction": round(scale, 6),
                        "shoulder_line_angle_deg": round(
                            math.degrees(math.atan2(float(shoulder_line[1]), float(shoulder_line[0]))), 3
                        ),
                        "joint_angles_deg": joint_angles,
                        "nearest_combatant_observation": nearest_other_actor,
                        "root_velocity_camera_compensated_body_lengths_s": velocity,
                        "camera_motion_compensation": camera_quality,
                    }
                    block_rows.append(row)
                    block_accepted += 1
                    accepted_total += 1
                    previous_center = center
                    previous_motion_gray = gray
                    previous_motion_bbox = subject_bbox
                    previous_hip_pixels = hip_pixels
                    previous_pose_time = source_time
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
                    previous_motion_gray = None
                    previous_motion_bbox = None
                    previous_hip_pixels = None
                    previous_pose_time = None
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
    pose_quality = pose_quality_summary(track_path, sampled_total)
    relational_rows = 0
    pose_context_rows = 0
    box_context_rows = 0
    context_type_rows: dict[str, int] = {}
    with track_path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            observation = row.get("nearest_combatant_observation") or {}
            if (observation.get("identity_verified") is False
                    and float(observation.get("visibility_confidence", 0.0)) >= 0.50):
                relational_rows += 1
                observation_type = str(observation.get("observation_type", "unknown"))
                context_type_rows[observation_type] = context_type_rows.get(observation_type, 0) + 1
                if observation_type == "nearest_other_pose":
                    pose_context_rows += 1
                elif observation_type == "anonymous_other_actor_box":
                    box_context_rows += 1
    pose_quality["nearest_other_actor_rows"] = relational_rows
    pose_quality["nearest_other_pose_rows"] = pose_context_rows
    pose_quality["anonymous_box_context_rows"] = box_context_rows
    pose_quality["nearest_other_actor_observation_types"] = context_type_rows
    pose_quality["object_detections_total"] = object_detections_total
    pose_quality["person_detections_total"] = person_detections_total
    pose_quality["frames_with_person_box"] = frames_with_person_box
    pose_quality["anonymous_box_candidate_rows"] = anonymous_box_context_rows
    pose_quality["nearest_other_actor_coverage"] = round(
        relational_rows / max(1, int(pose_quality.get("accepted_pose_rows", 0))), 4
    )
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
        "pose_instances_total": pose_instances_total,
        "frames_with_multiple_poses": frames_with_multiple_poses,
        "multiple_pose_frame_rate": round(frames_with_multiple_poses / max(1, sampled_total), 4),
        "max_pose_instances_in_frame": max_pose_instances_in_frame,
        "crop_pose_refinement": {
            "enabled": True,
            "mode": "image",
            "max_person_boxes_per_frame": max_crop_boxes,
            "upscale_target_long_edge_px": 512,
            "refine_trigger": "no full-frame identity candidate or low arm/leg landmark visibility",
            "frames_attempted": crop_refinement_frames,
            "box_crops_attempted": crop_refinement_attempts,
            "pose_candidates_returned": crop_pose_candidates_total,
            "identity_gate_accepted_crop_rows": crop_identity_selected_rows,
            "appearance_threshold_unchanged": IDENTITY_THRESHOLD,
        },
        "object_detector": {
            "model": "efficientdet_lite0_int8",
            "score_threshold": 0.50,
            "category_allowlist_used_offline_only": ["person"],
            "category_and_detector_identity_persisted": False,
            "object_detections_total": object_detections_total,
            "person_detections_total": person_detections_total,
            "frames_with_person_box": frames_with_person_box,
            "anonymous_box_context_rows": anonymous_box_context_rows,
        },
        "appearance_accepted_frames": accepted_total,
        "identity_rate_among_pose_candidate_frames": round(overall_rate, 5),
        "accepted_pose_rows_written": track_rows,
        "pose_quality": pose_quality,
        "appearance_score_threshold": IDENTITY_THRESHOLD,
        "mediapipe_num_poses": 8,
        "mediapipe_detection_confidence": 0.35,
        "secondary_pose_visibility_threshold": 0.35,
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
    parser.add_argument("--object-model", type=Path, required=True)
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
        if not args.object_model.is_file():
            raise RuntimeError(f"Object detector model file is missing: {args.object_model}")
        report["object_detector_model"] = "efficientdet_lite0_int8"
        report.update(process_video(video, args.model, args.object_model, out, media))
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
        "camera_compensated_velocity_coverage": (report.get("pose_quality") or {}).get("camera_compensated_velocity_coverage"),
        "anonymous_box_context_rows": (report.get("pose_quality") or {}).get("anonymous_box_context_rows"),
        "nearest_other_actor_coverage": (report.get("pose_quality") or {}).get("nearest_other_actor_coverage"),
        "arm_visibility_ge_035": ((report.get("pose_quality") or {}).get("arms") or {}).get("rows_ge_035"),
        "leg_visibility_ge_035": ((report.get("pose_quality") or {}).get("legs") or {}).get("rows_ge_035"),
        "error": report.get("error"),
    }, indent=2), flush=True)
    return 0 if report.get("status") == "complete_duration_pose_capture_passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
