import unittest

from sedentary.camera import EmptySeatGuard, PresenceDebouncer
from sedentary.state import SedentaryTracker

try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None


@unittest.skipUnless(cv2 is not None, "requires OpenCV")
class EmptySeatTests(unittest.TestCase):
    def setUp(self):
        self.guard = EmptySeatGuard()
        self.chair = np.full((216, 250, 3), 65, dtype=np.uint8)
        self.chair[54:155, 80:170] = 135
        self.empty = self.guard.signature(cv2, self.chair)
        self.guard.empty = {2: self.empty}

    def test_five_second_confirmation_does_not_let_chair_stop_ten_minute_break(self):
        timer = SedentaryTracker(1500, 600)
        timer.work_seconds = 1500
        timer.reminder_active = True
        gate = PresenceDebouncer(5, 5)
        for t in range(6):
            gate.update(False, t)
        for t in range(6, 606):
            label = "上半身" if t >= 15 else None
            raw = self.guard.accepts(2, label, self.empty)
            present = gate.update(raw, t)
            self.assertFalse(present)
            snap = timer.tick(present, 1)
            self.assertEqual(snap.break_completed, t == 605)

    def test_motionless_return_and_departure(self):
        person = self.chair.copy()
        person[25:175, 45:145] = 188
        occupied = self.guard.signature(cv2, person)
        gate = PresenceDebouncer(5, 5)
        for t in range(6):
            gate.update(False, t)
        for t in range(6, 31):
            self.assertEqual(gate.update(self.guard.accepts(2, "上半身", occupied), t), t >= 11)
        for t in range(31, 37):
            self.assertEqual(gate.update(self.guard.accepts(2, "上半身", self.empty), t), t < 36)

    def test_exposure_noise_faces_and_independent_regions(self):
        changed = self.empty + 35
        changed[2:6, 4:8] += 40
        for label in ("上半身", "全身", "人体"):
            self.assertFalse(self.guard.accepts(2, label, changed))
            self.assertTrue(self.guard.accepts(1, label, changed))
        for face in ("正脸", "侧脸"):
            self.assertTrue(self.guard.accepts(2, face, changed))

    def test_empty_reference_is_not_a_motion_trigger(self):
        self.assertFalse(self.guard.accepts(2, None, 255 - self.empty))
