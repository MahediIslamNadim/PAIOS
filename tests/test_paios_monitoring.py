"""Unit tests for paios_monitoring."""

from __future__ import annotations

import json
import unittest

from paios_monitoring import (
    AlertRule,
    MetricStore,
    TelemetryAggregator,
    compute_percentiles,
)


class TestPAIOSMonitoring(unittest.TestCase):
    def test_compute_percentiles(self) -> None:
        empty = compute_percentiles([])
        self.assertEqual(empty["count"], 0)

        vals = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
        stats = compute_percentiles(vals)
        self.assertEqual(stats["count"], 10)
        self.assertEqual(stats["min"], 10.0)
        self.assertEqual(stats["max"], 100.0)
        self.assertEqual(stats["p50"], 50.0)
        self.assertEqual(stats["p95"], 100.0)

    def test_metric_store_record_query_and_validation(self) -> None:
        store = MetricStore(":memory:")
        try:
            store.increment("tasks.completed", 2.0, tags={"domain": "research"}, ts=100.0)
            store.increment("tasks.completed", 3.0, tags={"domain": "coding"}, ts=200.0)
            store.record("llm.latency_ms", 120.5, kind="timing", ts=150.0)
            store.record("llm.latency_ms", 480.0, kind="timing", ts=250.0)

            rows = store.query("tasks.completed", since_ts=150.0)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["value"], 3.0)
            self.assertEqual(store.list_metric_names(), ["llm.latency_ms", "tasks.completed"])

            with self.assertRaises(ValueError):
                store.record("", 1.0)
            with self.assertRaises(ValueError):
                store.record("bad", 1.0, kind="histogram")
        finally:
            store.close()

    def test_alert_evaluation_with_cooldown_and_report(self) -> None:
        store = MetricStore(":memory:")
        try:
            agg = TelemetryAggregator(store)
            store.record("cpu.percent", 92.5, kind="gauge", ts=1000.0)
            store.increment("focus.sessions", 4.0, ts=1000.0)
            store.record("agent.latency_ms", 250.0, kind="timing", ts=1000.0)

            rules = [
                AlertRule(name="HighCPU", metric="cpu.percent", operator="gt", threshold=85.0, severity="critical", cooldown_sec=300),
                AlertRule(name="LowFocus", metric="focus.sessions", operator="lt", threshold=2.0, severity="warning"),
            ]

            first = agg.evaluate_alerts(rules, now_ts=1000.0)
            self.assertEqual(len(first), 1)
            self.assertEqual(first[0].rule_name, "HighCPU")

            # Suppressed during cooldown
            second = agg.evaluate_alerts(rules, now_ts=1100.0)
            self.assertEqual(len(second), 0)

            # Fires again after cooldown expires
            third = agg.evaluate_alerts(rules, now_ts=1400.0)
            self.assertEqual(len(third), 1)

            md = agg.build_report(output_format="markdown")
            self.assertIn("PAIOS Monitoring & Analytics Summary", md)
            self.assertIn("cpu.percent", md)

            js = json.loads(agg.build_report(output_format="json"))
            self.assertEqual(len(js["metrics"]), 3)

            alerts_js = json.loads(agg.export_alerts_json(first))
            self.assertEqual(alerts_js[0]["severity"], "critical")
        finally:
            store.close()


if __name__ == "__main__":
    unittest.main()
