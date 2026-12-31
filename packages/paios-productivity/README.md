# `paios-productivity`

Local-first, zero-dependency Python productivity engine implementing the core components specified in [`10-Productivity-p1.md`](../../10-Productivity-p1.md) and [`16-Database-Schema.md`](../../16-Database-Schema.md) (`plans`, `goals`, `habits`, and `focus_records`).

## Modules

| Module | Spec Alignment | Key Capabilities |
| :--- | :--- | :--- |
| `task_scheduler.py` | `plans`, Time Blocking, AI Planner | Energy-aware & Eisenhower priority scoring, DAG dependency resolution with cycle detection, Pomodoro / deep-work time-block allocation, and `productivity.plan.generated` / `productivity.task.completed` event emission |
| `habit_tracker.py` | `habits`, `goals` (OKRs) | SQLite (WAL mode) local-first persistence with UUID v4 keys, streak calculation with configurable freeze-day tolerance, rolling completion-rate analytics, hierarchical goal progress rollups, and milestone events |
| `focus_analytics.py` | `focus_records`, Deep Work & Pomodoro | Weighted multimodal focus scoring (`gaze`, `keyboard`, `mouse`, `reading`, `presence`), `focus_zone` classification (`deep`, `moderate`, `distracted`), peak-hour detection, context-switch penalty, and burnout-risk telemetry |

## Quick Start

```python
from datetime import date, datetime, timezone
from paios_productivity import (
    EnergyLevel,
    FocusAnalyzer,
    FocusRecord,
    HabitGoalStore,
    Priority,
    ProductivityTask,
    TaskScheduler,
    TimeWindow,
)

# 1. Schedule dependency-ordered, energy-matched time blocks
scheduler = TaskScheduler()
tasks = [
    ProductivityTask(
        task_id="t1",
        title="Design PID control loop",
        estimated_minutes=60,
        priority=Priority.URGENT_IMPORTANT,
        required_energy=EnergyLevel.HIGH,
    ),
    ProductivityTask(
        task_id="t2",
        title="Write unit tests for PID loop",
        estimated_minutes=45,
        priority=Priority.IMPORTANT,
        required_energy=EnergyLevel.MEDIUM,
        depends_on=("t1",),
    ),
]
plan = scheduler.build_daily_plan(
    plan_date=date(2027, 1, 1),
    tasks=tasks,
    windows=[
        TimeWindow(start_minute=9 * 60, end_minute=11 * 60, energy=EnergyLevel.HIGH),
        TimeWindow(start_minute=14 * 60, end_minute=16 * 60, energy=EnergyLevel.MEDIUM),
    ],
)
print(len(plan.time_blocks), plan.unscheduled_task_ids)

# 2. Track habits & goals locally in SQLite (WAL)
with HabitGoalStore(":memory:") as store:
    habit = store.create_habit(user_id="u1", name="Deep Work 90m", category="engineering")
    result = store.log_habit_completion(habit.habit_id, date(2027, 1, 1))
    print(result["streak_current"], result["events"])

# 3. Analyze focus telemetry
analyzer = FocusAnalyzer()
summary = analyzer.summarize_records([
    FocusRecord(
        timestamp=datetime(2027, 1, 1, 9, 30, tzinfo=timezone.utc),
        duration_seconds=1800,
        gaze_score=90,
        keyboard_score=85,
        mouse_score=80,
        reading_score=88,
        presence_score=95,
    )
])
print(summary.average_focus_score, summary.dominant_zone.value)
```

## Running Tests

```bash
python3 -m unittest discover -s packages/paios-productivity/tests -v
```
