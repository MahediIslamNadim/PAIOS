"""Local-first SQLite Health, Sleep Debt & Energy Readiness Tracker for PAIOS.

Implements the personal health & recovery domain (`13-Health-p*.md`) using
Python standard library only (SQLite + dataclasses) for offline-first use.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class DailyHealthLog:
    date_iso: str  # YYYY-MM-DD
    sleep_hours: float
    sleep_quality: int  # 1..5
    energy_level: int  # 1..5
    water_ml: int = 2000
    exercise_min: int = 0
    notes: str = ""


@dataclass(frozen=True)
class ReadinessReport:
    date_iso: str
    readiness_score: int  # 0..100
    band: str  # "peak", "steady", "recover"
    sleep_debt_7d_hours: float
    avg_sleep_7d_hours: float
    avg_energy_7d: float
    burnout_warning: bool
    recommendation: str


def compute_readiness_score(log: DailyHealthLog, target_sleep_hours: float = 7.5) -> int:
    """Compute a 0..100 daily readiness score from sleep, energy, hydration & movement."""
    sleep_ratio = min(1.0, max(0.0, log.sleep_hours / max(1.0, target_sleep_hours)))
    sleep_pts = sleep_ratio * 40.0
    quality_pts = ((max(1, min(5, log.sleep_quality)) - 1) / 4.0) * 20.0
    energy_pts = ((max(1, min(5, log.energy_level)) - 1) / 4.0) * 25.0
    water_pts = min(1.0, max(0.0, log.water_ml / 2500.0)) * 7.5
    exercise_pts = min(1.0, max(0.0, log.exercise_min / 30.0)) * 7.5
    return int(round(min(100.0, max(0.0, sleep_pts + quality_pts + energy_pts + water_pts + exercise_pts))))


class HealthTracker:
    """Thread-safe SQLite store for daily health logs and readiness analytics."""

    def __init__(self, db_path: str | Path = ":memory:", target_sleep_hours: float = 7.5) -> None:
        self.db_path = str(db_path)
        self.target_sleep_hours = max(4.0, float(target_sleep_hours))
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS health_logs (
                    date_iso TEXT PRIMARY KEY,
                    sleep_hours REAL NOT NULL,
                    sleep_quality INTEGER NOT NULL,
                    energy_level INTEGER NOT NULL,
                    water_ml INTEGER NOT NULL,
                    exercise_min INTEGER NOT NULL,
                    notes TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def log_day(self, entry: DailyHealthLog) -> int:
        """Upsert a daily health log and return its readiness score."""
        if not entry.date_iso or len(entry.date_iso) != 10:
            raise ValueError("date_iso must be formatted as YYYY-MM-DD")
        if entry.sleep_hours < 0 or entry.sleep_hours > 24:
            raise ValueError("sleep_hours must be in [0, 24]")
        if not (1 <= entry.sleep_quality <= 5):
            raise ValueError("sleep_quality must be in 1..5")
        if not (1 <= entry.energy_level <= 5):
            raise ValueError("energy_level must be in 1..5")
        if entry.water_ml < 0 or entry.exercise_min < 0:
            raise ValueError("water_ml and exercise_min must be non-negative")

        with self._lock:
            self._conn.execute(
                """
                INSERT INTO health_logs (date_iso, sleep_hours, sleep_quality, energy_level, water_ml, exercise_min, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(date_iso) DO UPDATE SET
                    sleep_hours=excluded.sleep_hours,
                    sleep_quality=excluded.sleep_quality,
                    energy_level=excluded.energy_level,
                    water_ml=excluded.water_ml,
                    exercise_min=excluded.exercise_min,
                    notes=excluded.notes
                """,
                (
                    entry.date_iso,
                    float(entry.sleep_hours),
                    int(entry.sleep_quality),
                    int(entry.energy_level),
                    int(entry.water_ml),
                    int(entry.exercise_min),
                    entry.notes or "",
                ),
            )
            self._conn.commit()
        return compute_readiness_score(entry, self.target_sleep_hours)

    def recent_logs(self, limit: int = 7) -> List[DailyHealthLog]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM health_logs ORDER BY date_iso DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        return [
            DailyHealthLog(
                date_iso=r["date_iso"],
                sleep_hours=r["sleep_hours"],
                sleep_quality=r["sleep_quality"],
                energy_level=r["energy_level"],
                water_ml=r["water_ml"],
                exercise_min=r["exercise_min"],
                notes=r["notes"],
            )
            for r in reversed(rows)
        ]

    def readiness_report(self) -> Optional[ReadinessReport]:
        logs = self.recent_logs(limit=7)
        if not logs:
            return None

        latest = logs[-1]
        score = compute_readiness_score(latest, self.target_sleep_hours)
        avg_sleep = round(sum(x.sleep_hours for x in logs) / len(logs), 2)
        avg_energy = round(sum(x.energy_level for x in logs) / len(logs), 2)
        sleep_debt = round(sum(max(0.0, self.target_sleep_hours - x.sleep_hours) for x in logs), 2)

        low_energy_streak = len(logs) >= 3 and all(x.energy_level <= 2 for x in logs[-3:])
        burnout_warning = sleep_debt >= 6.0 or low_energy_streak

        if score >= 80 and not burnout_warning:
            band = "peak"
            rec = "High readiness — schedule deep engineering or creative work."
        elif score >= 55 and not burnout_warning:
            band = "steady"
            rec = "Moderate readiness — focus on steady execution and protect tonight's sleep."
        else:
            band = "recover"
            rec = "Recovery priority — lighten deep-work load, hydrate, and aim for full sleep tonight."

        return ReadinessReport(
            date_iso=latest.date_iso,
            readiness_score=score,
            band=band,
            sleep_debt_7d_hours=sleep_debt,
            avg_sleep_7d_hours=avg_sleep,
            avg_energy_7d=avg_energy,
            burnout_warning=burnout_warning,
            recommendation=rec,
        )

    def export_summary(self, output_format: str = "markdown") -> str:
        rep = self.readiness_report()
        if output_format.lower() == "json":
            return json.dumps(asdict(rep) if rep else {"status": "empty"}, indent=2)
        if rep is None:
            return "# PAIOS Health & Readiness\n\nNo health logs recorded yet.\n"
        lines = [
            f"# PAIOS Health & Readiness ({rep.date_iso})",
            "",
            f"- **Readiness Score:** {rep.readiness_score}/100 (`{rep.band}`)",
            f"- **7-Day Avg Sleep:** {rep.avg_sleep_7d_hours}h (debt: {rep.sleep_debt_7d_hours}h)",
            f"- **7-Day Avg Energy:** {rep.avg_energy_7d}/5",
            f"- **Burnout Warning:** {'YES' if rep.burnout_warning else 'No'}",
            f"- **Recommendation:** {rep.recommendation}",
        ]
        return "\n".join(lines) + "\n"

    def close(self) -> None:
        with self._lock:
            self._conn.close()
