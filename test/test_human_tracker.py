from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from human_tracker import PersonTracker


def face(identity, x=100, y=70):
    return np.array([x, y, 60, 90, x + 18, y + 25, x + 42, y + 25, x + 30, y + 45,
                     x + 20, y + 65, x + 40, y + 65, identity], dtype=np.float32)


class FakeVision:
    def __init__(self):
        self.faces = [face(1)]; self.detections = self.recognitions = 0
        self.regions = []

    def detect(self, image, region=None):
        self.detections += 1; self.regions.append(region)
        return [row.copy() for row in self.faces]

    def feature(self, image, row, scale):
        self.recognitions += 1
        return {1: np.array([1., 0.]), 2: np.array([0., 1.]), 3: np.array([.99, .1])}[int(row[-1])]


class HumanTrackerCheck(unittest.TestCase):
    def setUp(self):
        self.vision = FakeVision(); self.tracker = PersonTracker(self.vision)
        self.image = np.random.default_rng(4).integers(0, 255, (240, 320, 3), dtype=np.uint8)

    def acquire(self):
        for now in (0, .34, .68):
            packet = self.tracker.process(self.image, now)
        self.assertTrue(packet['detected']); self.assertEqual(self.tracker.state, 'tracking')

    def test_first_person_stays_locked_and_identity_never_expires(self):
        self.acquire(); original = self.tracker.identity.copy()
        self.tracker.lost(); self.vision.faces = [face(2)]
        for now in (100, 101.1, 10000, 10001.1):
            self.assertFalse(self.tracker.process(self.image, now)['detected'])
        np.testing.assert_array_equal(self.tracker.identity, original)
        self.assertEqual(self.tracker.state, 'waiting-for-locked-person')
        self.vision.faces = [face(2, 230), face(1, 30)]
        self.assertFalse(self.tracker.process(self.image, 10002.2)['detected'])
        packet = self.tracker.process(self.image, 10003.3)
        self.assertTrue(packet['detected']); self.assertAlmostEqual(packet['x'], 60 / 320)
        np.testing.assert_array_equal(self.tracker.identity, original)

    def test_crossing_ambiguity_and_similar_faces_pause_without_reassigning(self):
        self.acquire(); original = self.tracker.identity.copy()
        self.vision.faces = [face(1, 100), face(2, 110)]
        with patch.object(self.tracker, 'flow', return_value=True):
            self.assertFalse(self.tracker.process(self.image, 1.1)['detected'])
        self.vision.faces = [face(1, 40), face(3, 230)]
        self.assertFalse(self.tracker.process(self.image, 2.2)['detected'])
        self.vision.faces = [face(2, 100)]
        self.assertFalse(self.tracker.process(self.image, 3.3)['detected'])
        np.testing.assert_array_equal(self.tracker.identity, original)

    def test_eye_midpoint_follows_motion_between_detections(self):
        self.vision.faces[0][4:8] = [112, 90, 136, 96]
        for now in (0, .34, .68):
            packet = self.tracker.process(self.image, now)
        self.assertAlmostEqual(packet['x'], 124 / 320)
        self.assertAlmostEqual(packet['y'], 93 / 240)
        moved = cv2.warpAffine(self.image, np.float32([[1, 0, 5], [0, 1, 3]]), (320, 240))
        packet = self.tracker.process(moved, .74)
        self.assertEqual(self.vision.detections, 3)
        self.assertAlmostEqual(packet['x'] * 320, 129, delta=.3)
        self.assertAlmostEqual(packet['y'] * 240, 96, delta=.3)

    def test_flow_tracks_motion_and_rejects_blank_occlusion(self):
        gray = cv2.cvtColor(self.image, cv2.COLOR_BGR2GRAY)
        self.tracker.seed(gray, face(1))
        moved = cv2.warpAffine(gray, np.float32([[1, 0, 5], [0, 1, 3]]), (320, 240))
        self.assertTrue(self.tracker.flow(moved))
        np.testing.assert_allclose(self.tracker.face[:2], [105, 73], atol=.3)
        self.assertFalse(self.tracker.flow(np.zeros_like(gray)))

    def test_visible_tracking_checks_roi_and_limits_identity_calls(self):
        self.acquire(); start_calls = self.vision.recognitions
        with patch.object(self.tracker, 'flow', return_value=True):
            for step in range(1, 91):
                self.assertTrue(self.tracker.process(self.image, .68 + step / 15)['detected'])
        self.assertLessEqual(self.vision.recognitions - start_calls, 3)
        self.assertTrue(all(region is not None for region in self.vision.regions[3:]))
    def test_mirror_and_acquisition_cannot_change_person_mid_confirmation(self):
        self.tracker.mirror = True
        self.tracker.process(self.image, 0)
        self.vision.faces = [face(2)]
        self.assertFalse(self.tracker.process(self.image, .34)['detected'])
        self.assertIsNone(self.tracker.identity)
        for now in (1, 1.34, 1.68): packet = self.tracker.process(self.image, now)
        self.assertTrue(packet['detected'])
        self.assertAlmostEqual(packet['x'], 1 - 130 / 320, places=3)

    def test_horizontal_mirroring_reverses_x_only_and_keeps_identity(self):
        original = PersonTracker(FakeVision(), mirror=False)
        mirrored = PersonTracker(FakeVision(), mirror=True)
        for now in (0, .34, .68):
            first = original.process(self.image, now)
            second = mirrored.process(self.image, now)
        self.assertTrue(first['detected']); self.assertTrue(second['detected'])
        self.assertLess(first['x'], .5); self.assertGreater(second['x'], .5)
        self.assertAlmostEqual(first['x'] + second['x'], 1)
        self.assertEqual(first['y'], second['y'])
        np.testing.assert_array_equal(original.identity, mirrored.identity)

    def test_crowd_identity_work_is_bounded(self):
        self.acquire(); self.tracker.lost()
        self.vision.faces = [face(2, x) for x in (0, 70, 140, 210)]
        count = self.vision.recognitions
        self.assertFalse(self.tracker.process(self.image, 2)['detected'])
        self.assertEqual(self.vision.recognitions, count)
