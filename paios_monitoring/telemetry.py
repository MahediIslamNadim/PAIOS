"""Local-first SQLite Telemetry, Alerting & Personal Analytics for PAIOS.

Implements the core design from `11-Monitoring-p*.md` and `12-Analytics-p*.md`
using only the Python standard library so it runs cleanly on any VPS or laptop
with zero external dependencies.
"""

from __future__ import annotations

import json
import math
import sqlite3
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence


def compute_percentiles(values: Sequence[float]) -> Dict[str, float]:
    """Return min, avg, p50, p95, p99, max for a numeric sequence."""
    if not values:
        return {"count": 0, "min": 0.0, "avg": 0.0, "p50": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0}
    ordered = sorted(float(v) for v in values)
    n = len(ordered)

    def _pct(p: float) -> float:
        idx = min(n - 1, max(0, int(math.ceil(p * n)) - 1))
        return round(ordered[idx], 3)

    return {
        "count": n,
        "min": round(ordered[0], 3),
        "avg": round(sum(ordered) / n, 3),
        "p50": _pct(0.50),
        "p95": _pct(0.95),
        "p99": _pct(0.99),
        "max": round(ordered[-1], 3),
    }


@dataclass(frozen=True)
class AlertRule:
    name: str
    metric: str
    operator: str  # "gt", "gte", "lt", "lte"
    threshold: float
    severity: str = "warning"  # "info", "warning", "critical"
    cooldown_sec: int = 300


@dataclass(frozen=True)
class AlertEvent:
    rule_name: str
    metric: str
    value: float
    threshold: float
    operator: str
    severity: str
    triggered_at: float
    message: str


class MetricStore:
    """Thread-safe SQLite-backed metric store (counters, gauges, timings)."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self.db_path = str(db_path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    value REAL NOT NULL,
                    tags_json TEXT NOT NULL,
                    ts REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_metrics_name_ts ON metrics (name, ts);
                """
            )
            self._conn.commit()

    def record(
        self,
        name: str,
        value: float,
        kind: str = "gauge",
        tags: Optional[Dict[str, str]] = None,
        ts: Optional[float] = None,
    ) -> None:
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("Metric name must be non-empty")
        clean_kind = kind.strip().lower()
        if clean_kind not in {"counter", "gauge", "timing"}:
            raise ValueError(f"Unsupported metric kind: {kind}")
        timestamp = float(ts if ts is not None else time.time())
        tags_str = json.dumps(tags or {}, sort_keys=True)
        with self._lock:
            self._conn.execute(
                "INSERT INTO metrics (name, kind, value, tags_json, ts) VALUES (?, ?, ?, ?, ?)",
                (clean_name, clean_kind, float(value), tags_str, timestamp),
            )
            self._conn.commit()

    def increment(self, name: str, delta: float = 1.0, tags: Optional[Dict[str, str]] = None, ts: Optional[float] = None) -> None:
        self.record(name, delta, kind="counter", tags=tags, ts=ts)

    def query(
        self,
        name: str,
        since_ts: Optional[float] = None,
        until_ts: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        clauses = ["name = ?"]
        params: List[Any] = [name]
        if since_ts is not None:
            clauses.append("ts >= ?")
            params.append(float(since_ts))
        if until_ts is not None:
            clauses.append("ts <= ?")
            params.append(float(until_ts))
        sql = f"SELECT name, kind, value, tags_json, ts FROM metrics WHERE {' AND '.join(clauses)} ORDER BY ts ASC"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [
            {
                "name": r["name"],
                "kind": r["kind"],
                "value": r["value"],
                "tags": json.loads(r["tags_json"]),
                "ts": r["ts"],
            }
            for r in rows
        ]

    def list_metric_names(self) -> List[str]:
        with self._lock:
            rows = self._conn.execute("SELECT DISTINCT name FROM metrics ORDER BY name ASC").fetchall()
        return [r["name"] for r in rows]

    def close(self) -> None:
        with self._lock:
            self._conn.close()


class TelemetryAggregator:
    """Evaluates alert rules with cooldowns and generates analytics summaries."""

    def __init__(self, store: MetricStore) -> None:
        self.store = store
        self._last_fired: Dict[str, float] = {}

    @staticmethod
    def _compare(value: float, operator: str, threshold: float) -> bool:
        if operator == "gt":
            return value > threshold
        if operator == "gte":
            return value >= threshold
        if operator == "lt":
            return value < threshold
        if operator == "lte":
            return value <= threshold
        raise ValueError(f"Unsupported operator: {operator}")

    def summarize_metric(self, name: str, since_ts: Optional[float] = None, until_ts: Optional[float] = None) -> Dict[str, Any]:
        rows = self.store.query(name, since_ts=since_ts, until_ts=until_ts)
        values = [r["value"] for r in rows]
        kind = rows[-1]["kind"] if rows else "unknown"
        stats = compute_percentiles(values)
        return {
            "name": name,
            "kind": kind,
            "sum": round(sum(values), 3),
            "latest": round(values[-1], 3) if values else 0.0,
            "stats": stats,
        }

    def evaluate_alerts(self, rules: Sequence[AlertRule], now_ts: Optional[float] = None) -> List[AlertEvent]:
        now = float(now_ts if now_ts is not None else time.time())
        events: List[AlertEvent] = []
        for rule in rules:
            rows = self.store.query(rule.metric)
            if not rows:
                continue
            latest = rows[-1]["value"]
            if not self._compare(latest, rule.operator, rule.threshold):
                continue
            last_ts = self._last_fired.get(rule.name)
            if last_ts is not None and (now - last_ts) < rule.cooldown_sec:
                continue
            self._last_fired[rule.name] = now
            events.append(
                AlertEvent(
                    rule_name=rule.name,
                    metric=rule.metric,
                    value=round(latest, 3),
                    threshold=rule.threshold,
                    operator=rule.operator,
                    severity=rule.severity,
                    triggered_at=now,
                    message=f"[{rule.severity.upper()}] {rule.name}: {rule.metric}={latest:.2f} ({rule.operator} {rule.threshold})",
                )
            )
        return events

    def build_report(self, since_ts: Optional[float] = None, output_format: str = "markdown") -> str:
        names = self.store.list_metric_names()
        summaries = [self.summarize_metric(n, since_ts=since_ts) for n in names]
        if output_format.lower() == "json":
            return json.dumps({"metrics": summaries}, indent=2)

        lines = ["# PAIOS Monitoring & Analytics Summary", ""]
        if not summaries:
            lines.append("No metrics recorded in the selected window.")
            return "\n".join(lines) + "\n"

        for s in summaries:
            st = s["stats"]
            if s["kind"] == "counter":
                lines.append(f"- **`{s['name']}`** (counter): total `{s['sum']}` across `{st['count']}` events")
            elif s["kind"] == "timing":
                lines.append(
                    f"- **`{s['name']}`** (timing): p50 `{st['p50']}`, p95 `{st['p95']}`, p99 `{st['p99']}`, max `{st['max']}`"
                )
            else:
                lines.append(f"- **`{s['name']}`** (gauge): latest `{s['latest']}`, avg `{st['avg']}`, max `{st['max']}`")
        return "\n".join(lines) + "\n"

    def export_alerts_json(self, events: Sequence[AlertEvent]) -> str:
        return json.dumps([asdict(e) for e in events], indent=2)
