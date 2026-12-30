"""Unit and integration tests for paios-core engines."""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))

from paios_core import (  # noqa: E402
    AuditLogChain,
    KnowledgeGraphStore,
    NodeRef,
    ReviewState,
    due_items,
    schedule_review,
)


class SpacedRepetitionTests(unittest.TestCase):
    def test_sm2_progression_and_interval_growth(self) -> None:
        day0 = date(2026, 12, 31)
        r1 = schedule_review(ReviewState(), quality=5, review_date=day0)
        self.assertFalse(r1.was_lapse)
        self.assertEqual(r1.interval_days, 1)
        self.assertEqual(r1.repetitions, 1)
        self.assertEqual(r1.status, "learning")
        self.assertEqual(r1.easiness_factor, 2.60)
        self.assertEqual(r1.next_review_date, date(2027, 1, 1))

        r2 = schedule_review(r1.state, quality=4, review_date=r1.next_review_date)
        self.assertEqual(r2.interval_days, 6)
        self.assertEqual(r2.repetitions, 2)
        self.assertEqual(r2.status, "review")
        self.assertEqual(r2.easiness_factor, 2.60)

        r3 = schedule_review(r2.state, quality=4, review_date=r2.next_review_date)
        self.assertEqual(r3.interval_days, 16)  # round(6 * 2.60) == 16
        self.assertEqual(r3.repetitions, 3)
        self.assertEqual(r3.state.review_count, 3)

    def test_sm2_lapse_resets_repetitions_and_enforces_ef_floor(self) -> None:
        state = ReviewState(
            easiness_factor=1.35,
            interval_days=12,
            repetitions=4,
            review_count=4,
            status="review",
        )
        res = schedule_review(state, quality=0, review_date=date(2026, 12, 31))
        self.assertTrue(res.was_lapse)
        self.assertEqual(res.repetitions, 0)
        self.assertEqual(res.interval_days, 1)
        self.assertEqual(res.status, "relearning")
        self.assertEqual(res.easiness_factor, 1.30)

    def test_invalid_quality_raises_value_error(self) -> None:
        for bad_quality in (-1, 6, True):
            with self.assertRaises(ValueError):
                schedule_review(ReviewState(), quality=bad_quality, review_date=date(2026, 12, 31))

    def test_due_items_orders_most_overdue_first_then_new(self) -> None:
        today = date(2026, 12, 31)
        items = [
            ("future", ReviewState(next_review_date=date(2027, 1, 5))),
            ("new-card", ReviewState()),
            ("due-today", ReviewState(next_review_date=today)),
            ("overdue-3d", ReviewState(next_review_date=date(2026, 12, 28))),
        ]
        ordered = due_items(items, as_of=today)
        self.assertEqual([item_id for item_id, _ in ordered], ["overdue-3d", "due-today", "new-card"])
        self.assertEqual(len(due_items(items, as_of=today, limit=2)), 2)


class KnowledgeGraphTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.kg = KnowledgeGraphStore(Path(self._tmpdir.name) / "kg.db")

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_upsert_neighbors_and_shortest_path_with_cycles(self) -> None:
        a = NodeRef("n1", "note")
        b = NodeRef("c1", "concept")
        c = NodeRef("p1", "project")
        d = NodeRef("f1", "firmware")

        edge_ab = self.kg.add_edge("n1", "note", "c1", "concept", "explains", weight=0.8)
        updated_ab = self.kg.add_edge(
            "n1", "note", "c1", "concept", "explains", weight=1.5, metadata={"source": "manual"}
        )
        self.assertEqual(edge_ab.id, updated_ab.id)
        self.assertEqual(updated_ab.weight, 1.5)
        self.assertEqual(updated_ab.metadata, {"source": "manual"})

        self.kg.add_edge("c1", "concept", "p1", "project", "applied_in", weight=1.2)
        self.kg.add_edge("p1", "project", "n1", "note", "references", weight=0.9)  # cycle
        self.kg.add_edge("p1", "project", "f1", "firmware", "runs", weight=1.0)

        self.assertEqual(self.kg.shortest_path(a, d), [a, b, c, d])
        self.assertIsNone(self.kg.shortest_path(d, a, undirected=False))
        self.assertEqual(self.kg.shortest_path(d, a, undirected=True), [d, c, a])

        hop1 = self.kg.subgraph(b, hops=1, undirected=True)
        self.assertEqual(len(hop1), 2)
        self.assertEqual(self.kg.stats(), {"edges": 4, "nodes": 4})

    def test_invalid_edge_inputs_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.kg.add_edge("n1", "note", "n1", "note", "self_loop")
        with self.assertRaises(ValueError):
            self.kg.add_edge("n1", "note", "n2", "note", "links", weight=0.0)


class AuditChainTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "audit.db"
        self.audit = AuditLogChain(self.db_path)

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_chain_append_verify_and_query(self) -> None:
        e1 = self.audit.append_event(
            action_type="subject.create",
            resource_type="subject",
            resource_id="subj-1",
            user_id="nadim",
            action_details={"name": "Flight Control"},
        )
        e2 = self.audit.append_event(
            action_type="note.create",
            resource_type="note",
            resource_id="note-1",
            user_id="nadim",
            action_details={"title": "PID Tuning"},
        )
        self.assertEqual(len(e1.checksum), 64)
        self.assertNotEqual(e1.checksum, e2.checksum)

        result = self.audit.verify_chain()
        self.assertTrue(result.valid)
        self.assertEqual(result.entries_checked, 2)

        queried = self.audit.query_events(user_id="nadim", action_type="note.create")
        self.assertEqual(len(queried), 1)
        self.assertEqual(queried[0].id, e2.id)

    def test_tampering_with_row_is_detected(self) -> None:
        e1 = self.audit.append_event(
            action_type="auth.login",
            resource_type="session",
            user_id="nadim",
            action_details={"method": "local"},
        )
        self.audit.append_event(
            action_type="note.delete",
            resource_type="note",
            resource_id="note-99",
            user_id="nadim",
        )

        # Simulate malicious direct DB edit on the first audit entry
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "UPDATE audit_log SET action_details = ? WHERE id = ?",
                ('{"method":"tampered"}', e1.id),
            )
            conn.commit()

        result = self.audit.verify_chain()
        self.assertFalse(result.valid)
        self.assertEqual(result.failed_id, e1.id)

    def test_deleting_middle_row_breaks_chain(self) -> None:
        self.audit.append_event(action_type="a", resource_type="r", user_id="u")
        e2 = self.audit.append_event(action_type="b", resource_type="r", user_id="u")
        e3 = self.audit.append_event(action_type="c", resource_type="r", user_id="u")

        with sqlite3.connect(self.db_path) as conn:
            conn.execute("DELETE FROM audit_log WHERE id = ?", (e2.id,))
            conn.commit()

        result = self.audit.verify_chain()
        self.assertFalse(result.valid)
        self.assertEqual(result.failed_id, e3.id)


if __name__ == "__main__":
    unittest.main()
