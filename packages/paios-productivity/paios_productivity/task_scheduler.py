"""Energy-aware task scheduler & time-blocking engine for PAIOS Productivity.

Aligns with `10-Productivity-p1.md` (Planner, Time Blocking, Events) and
`16-Database-Schema.md` (`plans` table).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
import uuid
from typing import Any, Iterable


class Priority(Enum):
    """Eisenhower-inspired priority tiers with numeric scheduling weights."""

    URGENT_IMPORTANT = 4
    IMPORTANT = 3
    URGENT = 2
    LOW = 1


class EnergyLevel(Enum):
    """Cognitive energy tier required by a task or available in a time window."""

    LOW = 1
    MEDIUM = 2
    HIGH = 3


class CyclicDependencyError(ValueError):
    """Raised when task dependencies contain a cycle."""


@dataclass(frozen=True)
class ProductivityEvent:
    """Domain event compatible with the PAIOS Event Store (`10-Productivity-p1.md`)."""

    event_type: str
    payload: dict[str, Any]
    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    occurred_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


@dataclass(frozen=True)
class ProductivityTask:
    """A schedulable unit of work connected to optional goals and dependencies."""

    task_id: str
    title: str
    estimated_minutes: int
    priority: Priority = Priority.IMPORTANT
    required_energy: EnergyLevel = EnergyLevel.MEDIUM
    due_date: date | None = None
    goal_id: str | None = None
    depends_on: tuple[str, ...] = ()
    category: str = "general"

    def __post_init__(self) -> None:
        if not self.task_id.strip():
            raise ValueError("task_id must be non-empty")
        if not self.title.strip():
            raise ValueError("title must be non-empty")
        if self.estimated_minutes <= 0:
            raise ValueError("estimated_minutes must be positive")


@dataclass(frozen=True)
class TimeWindow:
    """Available scheduling window expressed as minutes since midnight [0, 1440]."""

    start_minute: int
    end_minute: int
    energy: EnergyLevel = EnergyLevel.MEDIUM
    label: str = "focus"

    def __post_init__(self) -> None:
        if not (0 <= self.start_minute < self.end_minute <= 1440):
            raise ValueError(
                "TimeWindow must satisfy 0 <= start_minute < end_minute <= 1440"
            )

    @property
    def duration_minutes(self) -> int:
        return self.end_minute - self.start_minute


@dataclass(frozen=True)
class TimeBlock:
    """Allocated block inside a daily plan."""

    task_id: str
    title: str
    start_minute: int
    end_minute: int
    window_energy: EnergyLevel
    required_energy: EnergyLevel
    energy_fit: str
    goal_id: str | None = None

    @property
    def duration_minutes(self) -> int:
        return self.end_minute - self.start_minute

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "title": self.title,
            "start_minute": self.start_minute,
            "end_minute": self.end_minute,
            "duration_minutes": self.duration_minutes,
            "window_energy": self.window_energy.name.lower(),
            "required_energy": self.required_energy.name.lower(),
            "energy_fit": self.energy_fit,
            "goal_id": self.goal_id,
        }


@dataclass(frozen=True)
class DailyPlan:
    """Structured daily plan matching the `plans` schema entity."""

    plan_id: str
    plan_date: date
    time_blocks: tuple[TimeBlock, ...]
    unscheduled_task_ids: tuple[str, ...]
    utilization_ratio: float
    events: tuple[ProductivityEvent, ...] = ()

    def to_plan_record(self, user_id: str, title: str | None = None) -> dict[str, Any]:
        """Serialize to a dictionary aligned with `16-Database-Schema.md` (`plans`)."""
        return {
            "id": self.plan_id,
            "user_id": user_id,
            "plan_type": "daily",
            "date_range_start": self.plan_date.isoformat(),
            "date_range_end": self.plan_date.isoformat(),
            "title": title or f"Daily Plan - {self.plan_date.isoformat()}",
            "time_blocks": [block.to_dict() for block in self.time_blocks],
            "unscheduled_task_ids": list(self.unscheduled_task_ids),
            "utilization_ratio": self.utilization_ratio,
            "status": "active",
        }


class TaskScheduler:
    """Dependency-aware, energy-matched daily time-block scheduler."""

    def __init__(self, buffer_minutes: int = 5) -> None:
        if buffer_minutes < 0:
            raise ValueError("buffer_minutes must be non-negative")
        self.buffer_minutes = buffer_minutes

    @staticmethod
    def _urgency_bonus(task: ProductivityTask, plan_date: date) -> float:
        if task.due_date is None:
            return 0.0
        days_left = (task.due_date - plan_date).days
        if days_left <= 0:
            return 3.0
        if days_left == 1:
            return 2.0
        if days_left <= 3:
            return 1.0
        return 0.0

    def _task_score(self, task: ProductivityTask, plan_date: date) -> float:
        # Priority weight dominates; urgency and goal linkage break ties.
        goal_bonus = 0.5 if task.goal_id else 0.0
        return (
            task.priority.value * 10.0
            + self._urgency_bonus(task, plan_date) * 3.0
            + task.required_energy.value * 0.5
            + goal_bonus
        )

    def topological_order(
        self, tasks: Iterable[ProductivityTask], plan_date: date
    ) -> list[ProductivityTask]:
        """Return tasks in valid dependency order, prioritizing highest-value ready tasks.

        Raises `CyclicDependencyError` if a dependency cycle is detected or `KeyError`
        if a dependency references an unknown task_id.
        """
        task_map: dict[str, ProductivityTask] = {}
        for task in tasks:
            if task.task_id in task_map:
                raise ValueError(f"Duplicate task_id: {task.task_id}")
            task_map[task.task_id] = task

        in_degree: dict[str, int] = {tid: 0 for tid in task_map}
        dependents: dict[str, list[str]] = defaultdict(list)

        for task in task_map.values():
            for dep_id in task.depends_on:
                if dep_id not in task_map:
                    raise KeyError(
                        f"Task '{task.task_id}' depends on unknown task '{dep_id}'"
                    )
                dependents[dep_id].append(task.task_id)
                in_degree[task.task_id] += 1

        ready = [tid for tid, deg in in_degree.items() if deg == 0]
        ordered: list[ProductivityTask] = []

        while ready:
            ready.sort(
                key=lambda tid: (-self._task_score(task_map[tid], plan_date), tid)
            )
            current_id = ready.pop(0)
            ordered.append(task_map[current_id])
            for child_id in dependents[current_id]:
                in_degree[child_id] -= 1
                if in_degree[child_id] == 0:
                    ready.append(child_id)

        if len(ordered) != len(task_map):
            cycle_nodes = sorted(tid for tid, deg in in_degree.items() if deg > 0)
            raise CyclicDependencyError(
                f"Cyclic task dependency detected involving: {', '.join(cycle_nodes)}"
            )

        return ordered

    @staticmethod
    def _energy_fit(window_energy: EnergyLevel, required_energy: EnergyLevel) -> str:
        if window_energy == required_energy:
            return "optimal"
        if window_energy.value > required_energy.value:
            return "surplus"
        return "stretch"

    @staticmethod
    def _merge_and_validate_windows(windows: Iterable[TimeWindow]) -> list[TimeWindow]:
        sorted_windows = sorted(windows, key=lambda w: (w.start_minute, w.end_minute))
        for prev, curr in zip(sorted_windows, sorted_windows[1:]):
            if curr.start_minute < prev.end_minute:
                raise ValueError(
                    f"Overlapping time windows: [{prev.start_minute}, {prev.end_minute}) "
                    f"and [{curr.start_minute}, {curr.end_minute})"
                )
        return sorted_windows

    def build_daily_plan(
        self,
        plan_date: date,
        tasks: Iterable[ProductivityTask],
        windows: Iterable[TimeWindow],
    ) -> DailyPlan:
        """Allocate tasks into time windows respecting dependencies and energy levels."""
        ordered_tasks = self.topological_order(tasks, plan_date)
        sorted_windows = self._merge_and_validate_windows(windows)

        # Track remaining cursor per window: [current_start, end, energy]
        window_cursors: list[list[Any]] = [
            [w.start_minute, w.end_minute, w.energy] for w in sorted_windows
        ]
        completed_end_time: dict[str, int] = {}
        blocks: list[TimeBlock] = []
        unscheduled: list[str] = []

        for task in ordered_tasks:
            # Skip task if any dependency could not be scheduled
            if any(dep_id not in completed_end_time for dep_id in task.depends_on):
                unscheduled.append(task.task_id)
                continue

            earliest_start = max(
                (completed_end_time[dep_id] for dep_id in task.depends_on),
                default=0,
            )

            best_idx: int | None = None
            best_rank: tuple[int, int, int] | None = None

            for idx, (cursor, end_min, win_energy) in enumerate(window_cursors):
                effective_start = max(cursor, earliest_start)
                if effective_start + task.estimated_minutes > end_min:
                    continue
                # Prefer exact energy match, then surplus energy, then stretch; break ties by earliest start
                energy_diff = win_energy.value - task.required_energy.value
                if energy_diff == 0:
                    fit_tier = 0
                elif energy_diff > 0:
                    fit_tier = 1
                else:
                    fit_tier = 2
                rank = (fit_tier, abs(energy_diff), effective_start)
                if best_rank is None or rank < best_rank:
                    best_rank = rank
                    best_idx = idx

            if best_idx is None:
                unscheduled.append(task.task_id)
                continue

            cursor, end_min, win_energy = window_cursors[best_idx]
            start_min = max(cursor, earliest_start)
            finish_min = start_min + task.estimated_minutes
            window_cursors[best_idx][0] = min(end_min, finish_min + self.buffer_minutes)
            completed_end_time[task.task_id] = finish_min

            blocks.append(
                TimeBlock(
                    task_id=task.task_id,
                    title=task.title,
                    start_minute=start_min,
                    end_minute=finish_min,
                    window_energy=win_energy,
                    required_energy=task.required_energy,
                    energy_fit=self._energy_fit(win_energy, task.required_energy),
                    goal_id=task.goal_id,
                )
            )

        blocks.sort(key=lambda b: (b.start_minute, b.end_minute))
        total_capacity = sum(w.duration_minutes for w in sorted_windows)
        scheduled_minutes = sum(b.duration_minutes for b in blocks)
        utilization = (
            round(scheduled_minutes / total_capacity, 4) if total_capacity > 0 else 0.0
        )

        plan_id = str(uuid.uuid4())
        event = ProductivityEvent(
            event_type="productivity.plan.generated",
            payload={
                "plan_id": plan_id,
                "plan_date": plan_date.isoformat(),
                "scheduled_count": len(blocks),
                "unscheduled_count": len(unscheduled),
                "utilization_ratio": utilization,
            },
        )
        return DailyPlan(
            plan_id=plan_id,
            plan_date=plan_date,
            time_blocks=tuple(blocks),
            unscheduled_task_ids=tuple(unscheduled),
            utilization_ratio=utilization,
            events=(event,),
        )

    @staticmethod
    def build_task_completed_event(
        task: ProductivityTask, actual_minutes: int | None = None
    ) -> ProductivityEvent:
        """Create a `productivity.task.completed` domain event."""
        if actual_minutes is not None and actual_minutes < 0:
            raise ValueError("actual_minutes must be non-negative")
        return ProductivityEvent(
            event_type="productivity.task.completed",
            payload={
                "task_id": task.task_id,
                "title": task.title,
                "goal_id": task.goal_id,
                "estimated_minutes": task.estimated_minutes,
                "actual_minutes": actual_minutes,
            },
        )
