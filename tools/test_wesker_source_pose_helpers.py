#!/usr/bin/env python3
"""Unit tests for anonymous relative pose features in the public audit helper."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from wesker_source_pose_audit import nearest_other_actor_observation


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


if __name__ == "__main__":
    unittest.main(verbosity=2)
