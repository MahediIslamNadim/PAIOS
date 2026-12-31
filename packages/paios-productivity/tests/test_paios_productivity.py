"""Unit tests for the `paios-productivity` package."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import pathlib
import sys
import unittest

PACKAGE_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))

from paios_productivity import (  # noqa: E402
    CyclicDependencyError,
    EnergyLevel,
    FocusAnalyzer,
    FocusRecord,
    FocusZone,
    HabitGoalStore,
    KeyResult,
    Priority,
    ProductivityTask,
    SessionMode,
    TaskScheduler,
    TimeWindow,
)


class TestTaskScheduler(unittest.TestCase):
    def setUp(self) -> None:
        self.scheduler = TaskScheduler(buffer_minutes=5)
        self.plan_date = date(2027, 1, 1)

    def test_dependency_ordering_and_energy_matching(self) -> None:
        tasks = [
            ProductivityTask(
                task_id="t2",
                title="Write integration tests",
                estimated_minutes=45,
                priority=Priority.IMPORTANT,
                required_energy=EnergyLevel.MEDIUM,
                depends_on=("t1",),
            ),
            ProductivityTask(
                task_id="t1",
                title="Implement core scheduler",
                estimated_minutes=60,
                priority=Priority.URGENT_IMPORTANT,
                required_energy=EnergyLevel.HIGH,
                due_date=self.plan_date,
                goal_id="goal-1",
            ),
            ProductivityTask(
                task_id="t3",
                title="Organize bookmarks",
                estimated_minutes=30,
                priority=Priority.LOW,
                required_energy=EnergyLevel.LOW,
            ),
        ]
        windows = [
            TimeWindow(9 * 60, 11 * 60, EnergyLevel.HIGH, "morning-deep"),
            TimeWindow(13 * 60, 15 * 60, EnergyLevel.MEDIUM, "afternoon"),
            TimeWindow(16 * 60, 17 * 60, EnergyLevel.LOW, "wrap-up"),
        ]

        plan = self.scheduler.build_daily_plan(self.plan_date, tasks, windows)
        self.assertEqual(plan.unscheduled_task_ids, ())
        self.assertEqual(len(plan.time_blocks), 3)

        by_id = {b.task_id: b for b in plan.time_blocks}
        self.assertLessEqual(by_id["t1"].end_minute, by_id["t2"].start_minute)
        self.assertEqual(by_id["t1"].energy_fit, "optimal")
        self.assertEqual(by_id["t2"].energy_fit, "optimal")
        self.assertEqual(by_id["t3"].energy_fit, "optimal")
        self.assertEqual(plan.events[0].event_type, "productivity.plan.generated")

        record = plan.to_plan_record(user_id="user-1")
        self.assertEqual(record["plan_type"], "daily")
        self.assertEqual(len(record["time_blocks"]), 3)

    def test_cycle_detection_raises(self) -> None:
        tasks = [
            ProductivityTask("a", "Task A", 30, depends_on=("b",)),
            ProductivityTask("b", "Task B", 30, depends_on=("a",)),
        ]
        with self.assertRaises(CyclicDependencyError):
            self.scheduler.build_daily_plan(
                self.plan_date, tasks, [TimeWindow(9 * 60, 12 * 60)]
            )

    def test_unscheduled_cascades_to_dependents(self) -> None:
        tasks = [
            ProductivityTask("big", "Huge task", 180, priority=Priority.IMPORTANT),
            ProductivityTask("child", "Follow-up", 20, depends_on=("big",)),
        ]
        plan = self.scheduler.build_daily_plan(
            self.plan_date, tasks, [TimeWindow(9 * 60, 10 * 60)]
        )
        self.assertEqual(plan.time_blocks, ())
        self.assertEqual(plan.unscheduled_task_ids, ("big", "child"))

    def test_overlapping_windows_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.scheduler.build_daily_plan(
                self.plan_date,
                [],
                [TimeWindow(9 * 60, 11 * 60), TimeWindow(10 * 60, 12 * 60)],
            )

    def test_task_completed_event(self) -> None:
        task = ProductivityTask("t1", "Ship PR", 30, goal_id="g1")
        ev = self.scheduler.build_task_completed_event(task, actual_minutes=28)
        self.assertEqual(ev.event_type, "productivity.task.completed")
        self.assertEqual(ev.payload["actual_minutes"], 28)


class TestHabitGoalStore(unittest.TestCase):
    def test_habit_streaks_freeze_tolerance_and_milestones(self) -> None:
        with HabitGoalStore(":memory:") as store:
            habit = store.create_habit(
                user_id="u1",
                name="Daily Reading",
                category="learning",
                freeze_days_allowed=1,
            )
            start = date(2026, 12, 20)
            # Log 7 completions with a 1-day gap allowed by freeze_days_allowed=1
            offsets = [0, 1, 2, 4, 5, 6, 7]
            last_result = None
            for offset in offsets:
                last_result = store.log_habit_completion(
                    habit.habit_id, start + timedelta(days=offset)
                )

            assert last_result is not None
            self.assertEqual(last_result["streak_current"], 7)
            self.assertEqual(last_result["streak_longest"], 7)
            event_types = [e.event_type for e in last_result["events"]]
            self.assertIn("productivity.habit.completed", event_types)
            self.assertIn("productivity.milestone.reached", event_types)

            # Duplicate date is idempotent
            dup = store.log_habit_completion(habit.habit_id, start + timedelta(days=7))
            self.assertTrue(dup["already_logged"])
            self.assertEqual(dup["events"], ())

            # Rolling 10-day completion rate: 7 / 10 = 0.7
            rate = store.completion_rate(
                habit.habit_id, window_days=10, as_of=start + timedelta(days=9)
            )
            self.assertAlmostEqual(rate, 0.7, places=4)

    def test_goal_key_results_and_parent_rollup(self) -> None:
        with HabitGoalStore(":memory:") as store:
            parent = store.create_goal(user_id="u1", title="Launch PAIOS v1")
            child1 = store.create_goal(
                user_id="u1",
                title="Ship Productivity Package",
                parent_goal_id=parent.goal_id,
                key_results=(
                    KeyResult("kr1", "Modules implemented", target_value=4, current_value=1),
                ),
            )
            child2 = store.create_goal(
                user_id="u1",
                title="Write Specs",
                parent_goal_id=parent.goal_id,
                key_results=(
                    KeyResult("kr2", "Specs done", target_value=2, current_value=2),
                ),
            )

            self.assertEqual(child2.status, "completed")
            # Parent should average 25.0% and 100.0% => 62.5%
            parent_mid = store.get_goal(parent.goal_id)
            self.assertAlmostEqual(parent_mid.progress_percent, 62.5, places=2)
            self.assertEqual(parent_mid.status, "active")

            # Complete child1 -> both child1 and parent achieve 100%
            updated_child1, events = store.update_key_result(child1.goal_id, "kr1", 4)
            self.assertEqual(updated_child1.status, "completed")
            parent_done = store.get_goal(parent.goal_id)
            self.assertEqual(parent_done.progress_percent, 100.0)
            self.assertEqual(parent_done.status, "completed")

            achieved_ids = [
                e.payload["goal_id"]
                for e in events
                if e.event_type == "productivity.goal.achieved"
            ]
            self.assertIn(child1.goal_id, achieved_ids)
            self.assertIn(parent.goal_id, achieved_ids)


class TestFocusAnalyzer(unittest.TestCase):
    def setUp(self) -> None:
        self.analyzer = FocusAnalyzer()

    def test_session_lifecycle_events(self) -> None:
        t0 = datetime(2027, 1, 1, 9, 0, tzinfo=timezone.utc)
        t1 = t0 + timedelta(minutes=25)
        session, start_ev = self.analyzer.start_session(
            mode=SessionMode.POMODORO, started_at=t0
        )
        self.assertEqual(start_ev.event_type, "productivity.session.started")
        self.assertFalse(session.is_completed)

        done, end_ev = self.analyzer.complete_session(
            session, ended_at=t1, interruptions=1
        )
        self.assertTrue(done.is_completed)
        self.assertEqual(done.actual_minutes, 25.0)
        self.assertEqual(end_ev.event_type, "productivity.session.completed")

    def test_focus_scoring_peak_hours_and_burnout(self) -> None:
        records = [
            FocusRecord(
                timestamp=datetime(2027, 1, 1, 9, 0, tzinfo=timezone.utc),
                duration_seconds=3600,
                gaze_score=92,
                keyboard_score=88,
                mouse_score=85,
                reading_score=90,
                presence_score=95,
                context_switches=1,
            ),
            FocusRecord(
                timestamp=datetime(2027, 1, 1, 15, 0, tzinfo=timezone.utc),
                duration_seconds=1800,
                gaze_score=50,
                keyboard_score=45,
                mouse_score=40,
                reading_score=55,
                presence_score=60,
                context_switches=6,
            ),
        ]
        summary = self.analyzer.summarize_records(records)
        self.assertEqual(summary.total_focus_minutes, 90.0)
        self.assertEqual(summary.deep_work_minutes, 60.0)
        self.assertEqual(summary.dominant_zone, FocusZone.DEEP)
        self.assertEqual(summary.peak_hours, (9,))
        self.assertEqual(summary.total_context_switches, 7)
        self.assertEqual(summary.burnout_risk, "low")

    def test_empty_records_handled_gracefully(self) -> None:
        summary = self.analyzer.summarize_records([])
        self.assertEqual(summary.total_focus_minutes, 0.0)
        self.assertEqual(summary.burnout_risk, "low")


if __name__ == "__main__":
    unittest.main()
