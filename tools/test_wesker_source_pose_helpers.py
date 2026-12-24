#!/usr/bin/env python3
"""Unit tests for anonymous relative pose features in the public audit helper."""
# Includes pose-only and detector-box geometry contracts.
from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from wesker_source_pose_audit import (
    nearest_other_actor_observation,
    map_crop_landmarks_to_source,
    refine_pose_candidates_from_boxes,
)
from wesker_anonymous_box_geometry import nearest_anonymous_box_observation


def pose_at(hip_x: float, hip_y: float, torso_px: float = 200.0, visibility: float = 0.95):
    points = [SimpleNamespace(x=hip_x / 1000.0, y=hip_y / 1000.0, z=0.0, visibility=visibility)
              for _ in range(33)]
    for index, sign in ((11, -1.0), (12, 1.0)):
        points[index] = SimpleNamespace(
            x=(hip_x + sign * 40.0) / 1000.0,
            y=(hip_y - torso_px) / 1000.0,
            z=0.0,
            visibility=visibility,
        )
    for index, sign in ((23, -1.0), (24, 1.0)):
        points[index] = SimpleNamespace(
            x=(hip_x + sign * 30.0) / 1000.0,
            y=hip_y / 1000.0,
            z=0.0,
            visibility=visibility,
        )
    return points


class AnonymousNearestActorTests(unittest.TestCase):
    def setUp(self):
        self.subject = pose_at(500.0, 600.0, torso_px=200.0)
        self.subject_hip = np.array([500.0, 600.0], dtype=np.float64)

    def test_selects_nearest_other_pose_in_body_lengths(self):
        farther = pose_at(900.0, 600.0, torso_px=180.0)
        nearer = pose_at(600.0, 600.0, torso_px=190.0)
        observation = nearest_other_actor_observation(
            [self.subject, farther, nearer],
            self.subject,
            self.subject_hip,
            200.0,
            1000,
            1000,
        )
        self.assertIsNotNone(observation)
        self.assertAlmostEqual(observation["relative_x_body_lengths"], 0.5, places=3)
        self.assertAlmostEqual(observation["relative_y_body_lengths"], 0.0, places=3)
        self.assertAlmostEqual(observation["distance_body_lengths"], 0.5, places=3)
        self.assertFalse(observation["identity_verified"])
        self.assertEqual(observation["observation_type"], "nearest_other_pose")
        self.assertGreaterEqual(observation["visibility_confidence"], 0.35)
        self.assertNotIn("actor_id", observation)
        self.assertNotIn("character_name", observation)
        self.assertNotIn("entity_type", observation)

    def test_ignores_pose_with_unreliable_torso_visibility(self):
        invisible = pose_at(600.0, 600.0, visibility=0.20)
        self.assertIsNone(nearest_other_actor_observation(
            [self.subject, invisible], self.subject, self.subject_hip, 200.0, 1000, 1000
        ))

    def test_ignores_actor_outside_relational_context_gate(self):
        distant = pose_at(900.0, 600.0)
        self.assertIsNone(nearest_other_actor_observation(
            [self.subject, distant], self.subject, self.subject_hip, 40.0, 1000, 1000
        ))

    def test_ignores_degenerate_subject_scale(self):
        nearby = pose_at(600.0, 600.0)
        self.assertIsNone(nearest_other_actor_observation(
            [self.subject, nearby], self.subject, self.subject_hip, 1.0, 1000, 1000
        ))

    def test_returns_none_without_another_visible_actor(self):
        self.assertIsNone(nearest_other_actor_observation(
            [self.subject], self.subject, self.subject_hip, 200.0, 1000, 1000
        ))





    def test_box_crop_refinement_maps_pose_back_to_full_frame(self):
        class FakeCropLandmarker:
            def __init__(self):
                self.calls = 0

            def detect(self, image):
                self.calls += 1
                return SimpleNamespace(pose_landmarks=[pose_at(500.0, 500.0, torso_px=120.0)])

        fake = FakeCropLandmarker()
        frame = np.zeros((1000, 1000, 3), dtype=np.uint8)
        refined, attempted = refine_pose_candidates_from_boxes(
            frame,
            [{"bbox_xyxy": [400, 200, 600, 700], "score": 0.95}],
            fake,
            preferred_center=(0.5, 0.5),
            max_boxes=2,
        )
        self.assertEqual(attempted, 1)
        self.assertEqual(fake.calls, 1)
        self.assertEqual(len(refined), 1)
        self.assertEqual(len(refined[0]), 33)
        self.assertTrue(all(0.0 <= point.x <= 1.0 for point in refined[0]))
        self.assertTrue(all(0.0 <= point.y <= 1.0 for point in refined[0]))
        self.assertTrue(all(0.0 <= point.visibility <= 1.0 for point in refined[0]))

    def test_crop_landmarks_map_back_to_original_frame_coordinates(self):
        crop_points = [
            SimpleNamespace(x=0.25, y=0.50, z=0.20, visibility=0.91, presence=0.87)
            for _ in range(33)
        ]
        mapped = map_crop_landmarks_to_source(
            crop_points,
            crop_box=(100, 200, 300, 600),
            frame_width=1000,
            frame_height=800,
        )
        self.assertEqual(len(mapped), 33)
        self.assertAlmostEqual(mapped[0].x, 0.15, places=6)
        self.assertAlmostEqual(mapped[0].y, 0.50, places=6)
        self.assertAlmostEqual(mapped[0].z, 0.04, places=6)
        self.assertAlmostEqual(mapped[0].visibility, 0.91, places=6)
        self.assertAlmostEqual(mapped[0].presence, 0.87, places=6)

    def test_anonymous_box_detector_excludes_subject_and_chooses_nearest_other_body(self):
        observation = nearest_anonymous_box_observation(
            [
                {"bbox_xyxy": [430, 360, 570, 820], "score": 0.99},
                {"bbox_xyxy": [800, 250, 950, 700], "score": 0.88},
                {"bbox_xyxy": [600, 350, 720, 750], "score": 0.91},
            ],
            subject_bbox=(420, 350, 580, 820),
            subject_hip_pixels=(500.0, 600.0),
            subject_torso_scale_pixels=200.0,
            frame_width=1000,
            frame_height=1000,
        )
        self.assertIsNotNone(observation)
        self.assertAlmostEqual(observation["relative_x_body_lengths"], 0.8, places=3)
        self.assertAlmostEqual(observation["relative_y_body_lengths"], -0.25, places=3)
        self.assertAlmostEqual(observation["distance_body_lengths"], math.hypot(0.8, 0.25), places=3)
        self.assertEqual(observation["observation_type"], "anonymous_other_actor_box")
        self.assertFalse(observation["identity_verified"])
        self.assertNotIn("class_name", observation)
        self.assertNotIn("entity_type", observation)
        self.assertNotIn("actor_id", observation)

    def test_anonymous_box_detector_rejects_low_score_and_out_of_range_boxes(self):
        self.assertIsNone(nearest_anonymous_box_observation(
            [
                {"bbox_xyxy": [600, 350, 720, 750], "score": 0.49},
                {"bbox_xyxy": [960, 350, 999, 950], "score": 0.95},
            ],
            subject_bbox=(420, 350, 580, 820),
            subject_hip_pixels=(500.0, 600.0),
            subject_torso_scale_pixels=200.0,
            frame_width=1000,
            frame_height=1000,
        ))

    def test_anonymous_box_detector_rejects_degenerate_subject_geometry(self):
        self.assertIsNone(nearest_anonymous_box_observation(
            [{"bbox_xyxy": [600, 350, 720, 750], "score": 0.95}],
            subject_bbox=(420, 350, 580, 820),
            subject_hip_pixels=(500.0, 600.0),
            subject_torso_scale_pixels=1.0,
            frame_width=1000,
            frame_height=1000,
        ))

if __name__ == "__main__":
    unittest.main(verbosity=2)
