"""Local-first SQLite (WAL) habit & OKR goal tracker for PAIOS Productivity.

Aligns with `10-Productivity-p1.md` (Goal Manager, Habit Tracker, Events) and
`16-Database-Schema.md` (`habits` and `goals` tables).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import json
import sqlite3
import uuid
from typing import Any

from .task_scheduler import ProductivityEvent

STREAK_MILESTONES = (7, 21, 30, 66, 100, 365)


@dataclass(frozen=True)
class HabitRecord:
    """Habit entity aligned with `16-Database-Schema.md` (`habits`)."""

    habit_id: str
    user_id: str
    name: str
    description: str
    frequency: str
    category: str
    streak_current: int
    streak_longest: int
    total_completions: int
    completion_dates: tuple[str, ...]
    freeze_days_allowed: int
    status: str
    created_at: str


@dataclass(frozen=True)
class KeyResult:
    """Measurable key result attached to a goal."""

    key_result_id: str
    title: str
    target_value: float
    current_value: float = 0.0
    unit: str = "count"

    def __post_init__(self) -> None:
        if self.target_value <= 0:
            raise ValueError("target_value must be positive")
        if self.current_value < 0:
            raise ValueError("current_value must be non-negative")

    @property
    def progress_percent(self) -> float:
        return round(min(100.0, (self.current_value / self.target_value) * 100.0), 2)

    def to_dict(self) -> dict[str, Any]:
        return {
            "key_result_id": self.key_result_id,
            "title": self.title,
            "target_value": self.target_value,
            "current_value": self.current_value,
            "unit": self.unit,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> KeyResult:
        return cls(
            key_result_id=str(data["key_result_id"]),
            title=str(data["title"]),
            target_value=float(data["target_value"]),
            current_value=float(data.get("current_value", 0.0)),
            unit=str(data.get("unit", "count")),
        )


@dataclass(frozen=True)
class GoalRecord:
    """Goal entity aligned with `16-Database-Schema.md` (`goals`)."""

    goal_id: str
    user_id: str
    parent_goal_id: str | None
    title: str
    description: str
    goal_type: str
    category: str
    start_date: str | None
    target_date: str | None
    completed_date: str | None
    status: str
    progress_percent: float
    key_results: tuple[KeyResult, ...]
    created_at: str


class HabitGoalStore:
    """SQLite (WAL) local-first store for habits, streaks, and hierarchical OKR goals."""

    def __init__(self, db_path: str = ":memory:") -> None:
        self._conn = sqlite3.connect(db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA foreign_keys=ON;")
        self._init_schema()

    def __enter__(self) -> HabitGoalStore:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def close(self) -> None:
        self._conn.close()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS habits (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                frequency TEXT NOT NULL DEFAULT 'daily',
                category TEXT NOT NULL DEFAULT 'general',
                streak_current INTEGER NOT NULL DEFAULT 0,
                streak_longest INTEGER NOT NULL DEFAULT 0,
                total_completions INTEGER NOT NULL DEFAULT 0,
                completion_dates TEXT NOT NULL DEFAULT '[]',
                freeze_days_allowed INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS goals (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                parent_goal_id TEXT NULL REFERENCES goals(id),
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                goal_type TEXT NOT NULL DEFAULT 'okr',
                category TEXT NOT NULL DEFAULT 'general',
                start_date TEXT NULL,
                target_date TEXT NULL,
                completed_date TEXT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                progress_percent REAL NOT NULL DEFAULT 0.0,
                key_results TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_habits_user ON habits(user_id);
            CREATE INDEX IF NOT EXISTS idx_goals_user ON goals(user_id);
            CREATE INDEX IF NOT EXISTS idx_goals_parent ON goals(parent_goal_id);
            """
        )
        self._conn.commit()

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _compute_streaks(
        iso_dates: list[str], freeze_days_allowed: int
    ) -> tuple[int, int]:
        """Compute (current_streak, longest_streak) allowing up to N missed gap days."""
        if not iso_dates:
            return 0, 0
        parsed = sorted({date.fromisoformat(d) for d in iso_dates})
        max_gap = 1 + max(0, freeze_days_allowed)

        longest = 1
        running = 1
        for prev, curr in zip(parsed, parsed[1:]):
            gap = (curr - prev).days
            if gap <= max_gap:
                running += 1
                longest = max(longest, running)
            else:
                running = 1
        return running, longest

    def create_habit(
        self,
        user_id: str,
        name: str,
        description: str = "",
        frequency: str = "daily",
        category: str = "general",
        freeze_days_allowed: int = 0,
    ) -> HabitRecord:
        if not name.strip():
            raise ValueError("Habit name must be non-empty")
        if freeze_days_allowed < 0:
            raise ValueError("freeze_days_allowed must be non-negative")

        habit_id = str(uuid.uuid4())
        created_at = self._now_iso()
        self._conn.execute(
            """
            INSERT INTO habits (
                id, user_id, name, description, frequency, category,
                freeze_days_allowed, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                habit_id,
                user_id,
                name.strip(),
                description.strip(),
                frequency,
                category,
                freeze_days_allowed,
                created_at,
            ),
        )
        self._conn.commit()
        return self.get_habit(habit_id)

    def get_habit(self, habit_id: str) -> HabitRecord:
        row = self._conn.execute(
            "SELECT * FROM habits WHERE id = ?", (habit_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"Habit not found: {habit_id}")
        dates = tuple(json.loads(row["completion_dates"]))
        return HabitRecord(
            habit_id=row["id"],
            user_id=row["user_id"],
            name=row["name"],
            description=row["description"],
            frequency=row["frequency"],
            category=row["category"],
            streak_current=row["streak_current"],
            streak_longest=row["streak_longest"],
            total_completions=row["total_completions"],
            completion_dates=dates,
            freeze_days_allowed=row["freeze_days_allowed"],
            status=row["status"],
            created_at=row["created_at"],
        )

    def log_habit_completion(
        self, habit_id: str, completed_on: date
    ) -> dict[str, Any]:
        """Idempotently record a habit completion date and recalculate streaks."""
        habit = self.get_habit(habit_id)
        iso_day = completed_on.isoformat()
        dates = sorted(set(habit.completion_dates) | {iso_day})
        already_logged = iso_day in habit.completion_dates

        streak_current, streak_longest = self._compute_streaks(
            dates, habit.freeze_days_allowed
        )
        total = len(dates)

        self._conn.execute(
            """
            UPDATE habits
            SET streak_current = ?, streak_longest = ?, total_completions = ?,
                completion_dates = ?
            WHERE id = ?
            """,
            (streak_current, streak_longest, total, json.dumps(dates), habit_id),
        )
        self._conn.commit()

        events: list[ProductivityEvent] = []
        if not already_logged:
            events.append(
                ProductivityEvent(
                    event_type="productivity.habit.completed",
                    payload={
                        "habit_id": habit_id,
                        "date": iso_day,
                        "streak_current": streak_current,
                    },
                )
            )
            if (
                streak_current in STREAK_MILESTONES
                and streak_current > habit.streak_longest
            ):
                events.append(
                    ProductivityEvent(
                        event_type="productivity.milestone.reached",
                        payload={
                            "habit_id": habit_id,
                            "milestone_streak": streak_current,
                        },
                    )
                )

        return {
            "habit_id": habit_id,
            "already_logged": already_logged,
            "streak_current": streak_current,
            "streak_longest": streak_longest,
            "total_completions": total,
            "events": tuple(events),
        }

    def completion_rate(
        self, habit_id: str, window_days: int = 30, as_of: date | None = None
    ) -> float:
        """Return rolling completion rate in [0.0, 1.0] over the last `window_days`."""
        if window_days <= 0:
            raise ValueError("window_days must be positive")
        habit = self.get_habit(habit_id)
        end_day = as_of or datetime.now(timezone.utc).date()
        start_day = end_day - timedelta(days=window_days - 1)
        hits = sum(
            1
            for iso_d in habit.completion_dates
            if start_day <= date.fromisoformat(iso_d) <= end_day
        )
        return round(min(1.0, hits / window_days), 4)

    def create_goal(
        self,
        user_id: str,
        title: str,
        description: str = "",
        goal_type: str = "okr",
        category: str = "general",
        parent_goal_id: str | None = None,
        start_date: date | None = None,
        target_date: date | None = None,
        key_results: tuple[KeyResult, ...] = (),
    ) -> GoalRecord:
        if not title.strip():
            raise ValueError("Goal title must be non-empty")
        goal_id = str(uuid.uuid4())
        created_at = self._now_iso()
        progress = self._calculate_kr_progress(key_results)
        status = "completed" if key_results and progress >= 100.0 else "active"
        completed_date = (
            datetime.now(timezone.utc).date().isoformat()
            if status == "completed"
            else None
        )

        self._conn.execute(
            """
            INSERT INTO goals (
                id, user_id, parent_goal_id, title, description, goal_type, category,
                start_date, target_date, completed_date, status, progress_percent,
                key_results, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                goal_id,
                user_id,
                parent_goal_id,
                title.strip(),
                description.strip(),
                goal_type,
                category,
                start_date.isoformat() if start_date else None,
                target_date.isoformat() if target_date else None,
                completed_date,
                status,
                progress,
                json.dumps([kr.to_dict() for kr in key_results]),
                created_at,
            ),
        )
        self._conn.commit()
        if parent_goal_id:
            self._rollup_parent_goal(parent_goal_id)
        return self.get_goal(goal_id)

    def get_goal(self, goal_id: str) -> GoalRecord:
        row = self._conn.execute(
            "SELECT * FROM goals WHERE id = ?", (goal_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"Goal not found: {goal_id}")
        krs = tuple(KeyResult.from_dict(item) for item in json.loads(row["key_results"]))
        return GoalRecord(
            goal_id=row["id"],
            user_id=row["user_id"],
            parent_goal_id=row["parent_goal_id"],
            title=row["title"],
            description=row["description"],
            goal_type=row["goal_type"],
            category=row["category"],
            start_date=row["start_date"],
            target_date=row["target_date"],
            completed_date=row["completed_date"],
            status=row["status"],
            progress_percent=float(row["progress_percent"]),
            key_results=krs,
            created_at=row["created_at"],
        )

    @staticmethod
    def _calculate_kr_progress(key_results: tuple[KeyResult, ...]) -> float:
        if not key_results:
            return 0.0
        return round(
            sum(kr.progress_percent for kr in key_results) / len(key_results), 2
        )

    def update_key_result(
        self, goal_id: str, key_result_id: str, current_value: float
    ) -> tuple[GoalRecord, tuple[ProductivityEvent, ...]]:
        """Update a KeyResult value, recompute goal progress, and roll up to parent."""
        goal = self.get_goal(goal_id)
        updated_krs: list[KeyResult] = []
        found = False
        for kr in goal.key_results:
            if kr.key_result_id == key_result_id:
                found = True
                updated_krs.append(
                    KeyResult(
                        key_result_id=kr.key_result_id,
                        title=kr.title,
                        target_value=kr.target_value,
                        current_value=current_value,
                        unit=kr.unit,
                    )
                )
            else:
                updated_krs.append(kr)

        if not found:
            raise KeyError(f"KeyResult '{key_result_id}' not found on goal '{goal_id}'")

        progress = self._calculate_kr_progress(tuple(updated_krs))
        was_completed = goal.status == "completed"
        status = "completed" if progress >= 100.0 else "active"
        completed_date = (
            goal.completed_date or datetime.now(timezone.utc).date().isoformat()
            if status == "completed"
            else None
        )

        self._conn.execute(
            """
            UPDATE goals
            SET key_results = ?, progress_percent = ?, status = ?, completed_date = ?
            WHERE id = ?
            """,
            (
                json.dumps([kr.to_dict() for kr in updated_krs]),
                progress,
                status,
                completed_date,
                goal_id,
            ),
        )
        self._conn.commit()

        events: list[ProductivityEvent] = []
        if status == "completed" and not was_completed:
            events.append(
                ProductivityEvent(
                    event_type="productivity.goal.achieved",
                    payload={"goal_id": goal_id, "title": goal.title},
                )
            )

        if goal.parent_goal_id:
            parent_events = self._rollup_parent_goal(goal.parent_goal_id)
            events.extend(parent_events)

        return self.get_goal(goal_id), tuple(events)

    def _rollup_parent_goal(self, parent_goal_id: str) -> list[ProductivityEvent]:
        """Recompute a parent goal's progress from its child goals recursively."""
        parent = self.get_goal(parent_goal_id)
        rows = self._conn.execute(
            "SELECT progress_percent FROM goals WHERE parent_goal_id = ?",
            (parent_goal_id,),
        ).fetchall()
        if not rows:
            return []

        avg_progress = round(
            sum(float(r["progress_percent"]) for r in rows) / len(rows), 2
        )
        was_completed = parent.status == "completed"
        status = "completed" if avg_progress >= 100.0 else "active"
        completed_date = (
            parent.completed_date or datetime.now(timezone.utc).date().isoformat()
            if status == "completed"
            else None
        )

        self._conn.execute(
            """
            UPDATE goals
            SET progress_percent = ?, status = ?, completed_date = ?
            WHERE id = ?
            """,
            (avg_progress, status, completed_date, parent_goal_id),
        )
        self._conn.commit()

        events: list[ProductivityEvent] = []
        if status == "completed" and not was_completed:
            events.append(
                ProductivityEvent(
                    event_type="productivity.goal.achieved",
                    payload={"goal_id": parent_goal_id, "title": parent.title},
                )
            )
        if parent.parent_goal_id:
            events.extend(self._rollup_parent_goal(parent.parent_goal_id))
        return events
