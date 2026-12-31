"""Deep-work, Pomodoro, and focus telemetry analytics for PAIOS Productivity.

Aligns with `10-Productivity-p1.md` (Pomodoro Timer, Deep Work Sessions,
Productivity Analytics) and `16-Database-Schema.md` (`focus_records`).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import uuid
from typing import Iterable

from .task_scheduler import ProductivityEvent


class FocusZone(Enum):
    """Focus quality band stored in `focus_records.focus_zone`."""

    DEEP = "deep"
    MODERATE = "moderate"
    DISTRACTED = "distracted"


class SessionMode(Enum):
    """Supported focus timer modes."""

    POMODORO = "pomodoro"
    DEEP_WORK = "deep_work"
    STUDY = "study"


@dataclass(frozen=True)
class FocusRecord:
    """Telemetry snapshot aligned with `16-Database-Schema.md` (`focus_records`)."""

    timestamp: datetime
    duration_seconds: int
    gaze_score: int
    keyboard_score: int
    mouse_score: int
    reading_score: int
    presence_score: int
    session_id: str | None = None
    context_switches: int = 0

    def __post_init__(self) -> None:
        if self.duration_seconds <= 0:
            raise ValueError("duration_seconds must be positive")
        if self.context_switches < 0:
            raise ValueError("context_switches must be non-negative")
        for field_name in (
            "gaze_score",
            "keyboard_score",
            "mouse_score",
            "reading_score",
            "presence_score",
        ):
            value = getattr(self, field_name)
            if not (0 <= value <= 100):
                raise ValueError(f"{field_name} must be in [0, 100], got {value}")

    @property
    def focus_score(self) -> int:
        """Weighted multimodal focus score (0–100) minus context-switch penalty."""
        raw = (
            self.gaze_score * 0.25
            + self.keyboard_score * 0.20
            + self.mouse_score * 0.10
            + self.reading_score * 0.25
            + self.presence_score * 0.20
        )
        # Each context switch deducts 3 points, capped at 30 points
        penalty = min(30.0, self.context_switches * 3.0)
        return max(0, min(100, round(raw - penalty)))

    @property
    def focus_zone(self) -> FocusZone:
        score = self.focus_score
        if score >= 75:
            return FocusZone.DEEP
        if score >= 45:
            return FocusZone.MODERATE
        return FocusZone.DISTRACTED


@dataclass(frozen=True)
class FocusSession:
    """Lifecycle representation of a Pomodoro or Deep Work session."""

    session_id: str
    mode: SessionMode
    planned_minutes: int
    started_at: datetime
    ended_at: datetime | None = None
    interruptions: int = 0

    @property
    def is_completed(self) -> bool:
        return self.ended_at is not None

    @property
    def actual_minutes(self) -> float:
        if self.ended_at is None:
            return 0.0
        return round((self.ended_at - self.started_at).total_seconds() / 60.0, 2)


@dataclass(frozen=True)
class FocusSummary:
    """Aggregated focus analytics and burnout/overload warning report."""

    total_focus_minutes: float
    deep_work_minutes: float
    average_focus_score: float
    dominant_zone: FocusZone
    peak_hours: tuple[int, ...]
    total_context_switches: int
    burnout_risk: str
    recommendations: tuple[str, ...]


class FocusAnalyzer:
    """Computes focus telemetry summaries, peak hours, and session lifecycle events."""

    def start_session(
        self,
        mode: SessionMode = SessionMode.POMODORO,
        planned_minutes: int | None = None,
        started_at: datetime | None = None,
    ) -> tuple[FocusSession, ProductivityEvent]:
        default_minutes = 25 if mode == SessionMode.POMODORO else 90
        minutes = planned_minutes if planned_minutes is not None else default_minutes
        if minutes <= 0:
            raise ValueError("planned_minutes must be positive")
        start_ts = started_at or datetime.now(timezone.utc)
        session = FocusSession(
            session_id=str(uuid.uuid4()),
            mode=mode,
            planned_minutes=minutes,
            started_at=start_ts,
        )
        event = ProductivityEvent(
            event_type="productivity.session.started",
            payload={
                "session_id": session.session_id,
                "mode": mode.value,
                "planned_minutes": minutes,
                "started_at": start_ts.isoformat(),
            },
        )
        return session, event

    def complete_session(
        self,
        session: FocusSession,
        ended_at: datetime | None = None,
        interruptions: int = 0,
    ) -> tuple[FocusSession, ProductivityEvent]:
        if interruptions < 0:
            raise ValueError("interruptions must be non-negative")
        end_ts = ended_at or datetime.now(timezone.utc)
        if end_ts < session.started_at:
            raise ValueError("ended_at cannot precede started_at")
        completed = FocusSession(
            session_id=session.session_id,
            mode=session.mode,
            planned_minutes=session.planned_minutes,
            started_at=session.started_at,
            ended_at=end_ts,
            interruptions=interruptions,
        )
        event = ProductivityEvent(
            event_type="productivity.session.completed",
            payload={
                "session_id": completed.session_id,
                "mode": completed.mode.value,
                "planned_minutes": completed.planned_minutes,
                "actual_minutes": completed.actual_minutes,
                "interruptions": completed.interruptions,
            },
        )
        return completed, event

    def summarize_records(self, records: Iterable[FocusRecord]) -> FocusSummary:
        """Aggregate `FocusRecord` samples into actionable productivity telemetry."""
        items = list(records)
        if not items:
            return FocusSummary(
                total_focus_minutes=0.0,
                deep_work_minutes=0.0,
                average_focus_score=0.0,
                dominant_zone=FocusZone.MODERATE,
                peak_hours=(),
                total_context_switches=0,
                burnout_risk="low",
                recommendations=("Log a focus session to unlock personalized insights.",),
            )

        total_seconds = sum(r.duration_seconds for r in items)
        deep_seconds = sum(
            r.duration_seconds for r in items if r.focus_zone == FocusZone.DEEP
        )
        weighted_score = (
            sum(r.focus_score * r.duration_seconds for r in items) / total_seconds
        )
        total_switches = sum(r.context_switches for r in items)

        zone_seconds: dict[FocusZone, int] = defaultdict(int)
        hour_weighted_scores: dict[int, list[tuple[int, int]]] = defaultdict(list)
        for r in items:
            zone_seconds[r.focus_zone] += r.duration_seconds
            hour_weighted_scores[r.timestamp.hour].append(
                (r.focus_score, r.duration_seconds)
            )

        dominant_zone = max(
            zone_seconds.items(), key=lambda kv: (kv[1], kv[0].value)
        )[0]

        hour_avgs = [
            (
                hour,
                sum(score * secs for score, secs in entries)
                / sum(secs for _, secs in entries),
            )
            for hour, entries in hour_weighted_scores.items()
        ]
        hour_avgs.sort(key=lambda pair: (-pair[1], pair[0]))
        peak_hours = tuple(hour for hour, avg in hour_avgs[:3] if avg >= 70.0)

        total_minutes = round(total_seconds / 60.0, 2)
        deep_minutes = round(deep_seconds / 60.0, 2)
        switches_per_hour = (
            total_switches / (total_seconds / 3600.0) if total_seconds > 0 else 0.0
        )

        # Burnout & overload heuristics
        recommendations: list[str] = []
        if total_minutes >= 480 and weighted_score < 60:
            burnout_risk = "high"
            recommendations.append(
                "High workload with declining focus score; schedule a full recovery break."
            )
        elif total_minutes >= 360 or switches_per_hour >= 12:
            burnout_risk = "elevated"
            recommendations.append(
                "Reduce task fragmentation and insert 10-minute recovery buffers."
            )
        else:
            burnout_risk = "low"

        if switches_per_hour >= 8:
            recommendations.append(
                "Context-switch rate is elevated; batch notifications during deep-work blocks."
            )
        if peak_hours:
            hours_str = ", ".join(f"{h:02d}:00" for h in peak_hours)
            recommendations.append(
                f"Protect peak focus hours ({hours_str}) for high-energy deep work."
            )
        if not recommendations:
            recommendations.append(
                "Focus cadence is balanced; maintain current deep-work intervals."
            )

        return FocusSummary(
            total_focus_minutes=total_minutes,
            deep_work_minutes=deep_minutes,
            average_focus_score=round(weighted_score, 2),
            dominant_zone=dominant_zone,
            peak_hours=peak_hours,
            total_context_switches=total_switches,
            burnout_risk=burnout_risk,
            recommendations=tuple(recommendations),
        )
