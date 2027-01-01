"""Unit tests for packages/paios_research."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

PACKAGES_DIR = Path(__file__).resolve().parents[2]
if str(PACKAGES_DIR) not in sys.path:
    sys.path.insert(0, str(PACKAGES_DIR))

from paios_research import (
    ResearchWorkspace,
    export_bibtex,
    export_markdown_bibliography,
)


class TestResearchWorkspace(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = ResearchWorkspace(":memory:")

    def tearDown(self) -> None:
        self.ws.close()

    def test_source_deduplication_and_validation(self) -> None:
        s1 = self.ws.add_source(
            title="Attention Is All You Need",
            url="https://arxiv.org/abs/1706.03762",
            author="Ashish Vaswani",
            published_year=2017,
            trust_tier="peer_reviewed",
        )
        s2 = self.ws.add_source(
            title="attention is all you need",
            url="https://arxiv.org/abs/1706.03762",
            author="Ashish Vaswani",
            published_year=2017,
            trust_tier="peer_reviewed",
        )
        self.assertEqual(s1.source_id, s2.source_id)

        with self.assertRaises(ValueError):
            self.ws.add_source(title="Bad Tier", url="https://example.com", trust_tier="invalid")

    def test_audit_detects_uncited_weak_and_contradicted_claims(self) -> None:
        s_primary = self.ws.add_source(
            title="Official RF Spec",
            url="https://example.org/rf-spec",
            author="IEEE",
            published_year=2026,
            trust_tier="official_doc",
        )
        s_blog = self.ws.add_source(
            title="Anonymous Forum Post",
            url="https://example.net/post",
            author="Anon",
            published_year=2025,
            trust_tier="unverified",
        )

        c_good = self.ws.add_claim("drone-rf", "ELRS 2.4GHz supports 500Hz packet rate.")
        c_uncited = self.ws.add_claim("drone-rf", "Range reaches 100km on 10mW.")
        c_weak = self.ws.add_claim("drone-rf", "Unverified firmware hack doubles range.")
        c_conflict = self.ws.add_claim("drone-rf", "Telemetry is disabled above 250Hz.")

        self.ws.link_citation(c_good.claim_id, s_primary.source_id, stance="supports")
        self.ws.link_citation(c_weak.claim_id, s_blog.source_id, stance="supports")
        self.ws.link_citation(c_conflict.claim_id, s_primary.source_id, stance="supports")
        self.ws.link_citation(c_conflict.claim_id, s_blog.source_id, stance="contradicts")

        report = self.ws.audit_project_citations("drone-rf")
        self.assertEqual(report.total_claims, 4)
        self.assertEqual(report.uncited_claim_ids, [c_uncited.claim_id])
        self.assertEqual(report.weak_only_claim_ids, [c_weak.claim_id])
        self.assertEqual(report.contradicted_claim_ids, [c_conflict.claim_id])
        self.assertLess(report.citation_integrity_score, 100)

    def test_markdown_and_bibtex_bibliography_export(self) -> None:
        s1 = self.ws.add_source(
            title="Kalman Filter Basics",
            url="https://example.org/kalman",
            author="Rudolf Kalman",
            published_year=1960,
            trust_tier="peer_reviewed",
        )
        c1 = self.ws.add_claim("imu-fusion", "Kalman filters fuse gyro and accelerometer noise.")
        self.ws.link_citation(c1.claim_id, s1.source_id, stance="supports")

        sources = self.ws.list_project_sources("imu-fusion")
        md = export_markdown_bibliography(sources)
        self.assertIn("Rudolf Kalman", md)
        self.assertIn("https://example.org/kalman", md)

        bib = export_bibtex(sources)
        self.assertIn("@misc{kalman1960_", bib)
        self.assertIn("title = {Kalman Filter Basics}", bib)

    def test_file_backed_wal_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_file = str(Path(tmpdir) / "research.db")
            ws1 = ResearchWorkspace(db_file)
            src = ws1.add_source(title="PAIOS Spec", url="https://example.org/paios", trust_tier="primary")
            clm = ws1.add_claim("paios", "Local-first storage uses SQLite WAL.")
            ws1.link_citation(clm.claim_id, src.source_id)
            ws1.close()

            ws2 = ResearchWorkspace(db_file)
            report = ws2.audit_project_citations("paios")
            ws2.close()
            self.assertEqual(report.total_claims, 1)
            self.assertEqual(report.citation_integrity_score, 100)


if __name__ == "__main__":
    unittest.main()
