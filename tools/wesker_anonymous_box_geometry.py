#!/usr/bin/env python3
"""Anonymous relative bounding-box geometry for second-actor context.

Object detector category labels are used only upstream to filter likely human
figures. This module exports no class, identity, UUID, registry ID, or name.
"""
from __future__ import annotations

import math
from typing import Any


def _area(box: tuple[float, float, float, float]) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def _intersection_area(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> float:
    width = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    height = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    return width * height


def nearest_anonymous_box_observation(
    detections: list[dict[str, Any]],
    subject_bbox: tuple[float, float, float, float],
    subject_hip_pixels: tuple[float, float],
    subject_torso_scale_pixels: float,
    frame_width: int,
    frame_height: int,
    score_threshold: float = 0.50,
) -> dict[str, Any] | None:
    """Select the nearest distinct, score-qualified body box in subject units.

    Detections must contain only numeric bbox_xyxy and score fields. Any class
    label or detector-local identity must be stripped before this call.
    """
    if (
        subject_torso_scale_pixels <= 1.0
        or frame_width <= 0
        or frame_height <= 0
        or _area(subject_bbox) <= 1.0
    ):
        return None

    subject_area = _area(subject_bbox)
    candidates: list[tuple[float, dict[str, Any]]] = []
    for detection in detections:
        try:
            raw_box = detection.get("bbox_xyxy")
            score = float(detection.get("score", 0.0))
            if raw_box is None or len(raw_box) != 4:
                continue
            x0, y0, x1, y1 = (float(value) for value in raw_box)
        except (TypeError, ValueError):
            continue

        if not math.isfinite(score) or score < score_threshold:
            continue
        if not all(math.isfinite(value) for value in (x0, y0, x1, y1)):
            continue
        x0 = min(max(0.0, x0), float(frame_width))
        x1 = min(max(0.0, x1), float(frame_width))
        y0 = min(max(0.0, y0), float(frame_height))
        y1 = min(max(0.0, y1), float(frame_height))
        box = (x0, y0, x1, y1)
        box_width, box_height = x1 - x0, y1 - y0
        if box_width <= 2.0 or box_height <= 4.0:
            continue
        aspect = box_width / box_height
        if not 0.10 <= aspect <= 1.30:
            continue

        # A detection covering most of the selected subject's pose box is the
        # subject itself, not a second actor. Ignore it conservatively.
        subject_overlap = _intersection_area(box, subject_bbox) / subject_area
        if subject_overlap >= 0.65:
            continue

        height_ratio = box_height / subject_torso_scale_pixels
        if not 0.55 <= height_ratio <= 6.0:
            continue

        center_x = (x0 + x1) * 0.5
        center_y = (y0 + y1) * 0.5
        relative_x = (center_x - float(subject_hip_pixels[0])) / subject_torso_scale_pixels
        relative_y = (center_y - float(subject_hip_pixels[1])) / subject_torso_scale_pixels
        distance = math.hypot(relative_x, relative_y)
        if not 0.35 <= distance <= 8.0:
            continue

        observation = {
            "relative_x_body_lengths": round(relative_x, 5),
            "relative_y_body_lengths": round(relative_y, 5),
            "distance_body_lengths": round(distance, 5),
            "torso_scale_ratio": round(height_ratio, 5),
            "visibility_confidence": round(min(1.0, score), 4),
            "observation_type": "anonymous_other_actor_box",
            "identity_verified": False,
        }
        candidates.append((distance, observation))

    if not candidates:
        return None
    return min(candidates, key=lambda item: item[0])[1]
