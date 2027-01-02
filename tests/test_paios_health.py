"""Unit tests for paios_health."""

from __future__ import annotations

import json
import unittest

from paios_health import DailyHealthLog, HealthTracker, compute_readiness_score


class TestPAIOSHealth(unittest.TestCase):
    def test_readiness_score_bounds_and_validation(self) -> None:
        peak = DailyHealthLog("2027-01-01", sleep_hours=8.0, sleep_quality=5, energy_level=5, water_ml=2500, exercise_min=35)
        self.assertEqual(compute_readiness_score(peak), 100)

        tracker = HealthTracker(":memory:")
        try:
            with self.assertRaises(ValueError):
                tracker.log_day(DailyHealthLog("bad-date", 7.0, 4, 4))
            with self.assertRaises(ValueError):
                tracker.log_day(DailyHealthLog("2027-01-01", 7.0, 6, 4))
        finally:
            tracker.close()

    def test_sleep_debt_burnout_warning_and_exports(self) -> None:
        tracker = HealthTracker(":memory:", target_sleep_hours=7.5)
        try:
            tracker.log_day(DailyHealthLog("2027-01-01", sleep_hours=5.0, sleep_quality=2, energy_level=2, water_ml=1500, exercise_min=0))
            tracker.log_day(DailyHealthLog("2027-01-02", sleep_hours=5.0, sleep_quality=2, energy_level=2, water_ml=1500, exercise_min=0))
            tracker.log_day(DailyHealthLog("2027-01-03", sleep_hours=5.0, sleep_quality=2, energy_level=2, water_ml=1500, exercise_min=0))

            rep = tracker.readiness_report()
            assert rep is not None
            self.assertEqual(rep.band, "recover")
            self.assertTrue(rep.burnout_warning)
            self.assertAlmostEqual(rep.sleep_debt_7d_hours, 7.5, places=2)

            md = tracker.export_summary("markdown")
            self.assertIn("PAIOS Health & Readiness", md)
            self.assertIn("Burnout Warning:** YES", md)

            js = json.loads(tracker.export_summary("json"))
            self.assertEqual(js["band"], "recover")
        finally:
            tracker.close()


if __name__ == "__main__":
    unittest.main()
