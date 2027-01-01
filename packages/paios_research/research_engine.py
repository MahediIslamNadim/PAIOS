"""Local-first Research Workspace, Citation Verifier, and Bibliography Exporter for PAIOS.

Zero external dependencies (Python stdlib + SQLite WAL).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import re
import sqlite3
from typing import Dict, List, Optional, Sequence


VALID_TRUST_TIERS = ("primary", "peer_reviewed", "official_doc", "secondary", "unverified")
VALID_STANCES = ("supports", "contradicts", "neutral")


@dataclass(frozen=True)
class SourceRecord:
    source_id: str
    title: str
    url: str
    author: str
    published_year: int
    trust_tier: str
    content_hash: str
    added_at: str


@dataclass(frozen=True)
class ClaimRecord:
    claim_id: str
    project: str
    statement: str
    created_at: str


@dataclass
class CitationAuditReport:
    project: str
    total_claims: int
    uncited_claim_ids: List[str] = field(default_factory=list)
    weak_only_claim_ids: List[str] = field(default_factory=list)
    contradicted_claim_ids: List[str] = field(default_factory=list)
    citation_integrity_score: int = 100


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


class ResearchWorkspace:
    """SQLite-backed local-first store for research sources, claims, and citation links."""

    def __init__(self, db_path: str = ":memory:") -> None:
        self._conn = sqlite3.connect(db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON;")
        if db_path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL;")
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sources (
                source_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                author TEXT NOT NULL,
                published_year INTEGER NOT NULL,
                trust_tier TEXT NOT NULL,
                content_hash TEXT NOT NULL UNIQUE,
                added_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS claims (
                claim_id TEXT PRIMARY KEY,
                project TEXT NOT NULL,
                statement TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS claim_citations (
                claim_id TEXT NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
                source_id TEXT NOT NULL REFERENCES sources(source_id) ON DELETE CASCADE,
                stance TEXT NOT NULL,
                excerpt TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (claim_id, source_id)
            );
            """
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def add_source(
        self,
        title: str,
        url: str,
        author: str = "Unknown",
        published_year: int = 2026,
        trust_tier: str = "secondary",
        raw_content: Optional[str] = None,
    ) -> SourceRecord:
        """Insert a source or return the existing deduplicated source by content_hash."""
        if not title.strip() or not url.strip():
            raise ValueError("Source title and url must be non-empty.")
        if trust_tier not in VALID_TRUST_TIERS:
            raise ValueError(f"Invalid trust_tier '{trust_tier}'; expected one of {VALID_TRUST_TIERS}.")

        fingerprint_input = raw_content if raw_content is not None else f"{title.strip().lower()}|{url.strip()}"
        content_hash = _sha256_text(fingerprint_input)

        existing = self._conn.execute(
            "SELECT * FROM sources WHERE content_hash = ?", (content_hash,)
        ).fetchone()
        if existing:
            return SourceRecord(**dict(existing))

        source_id = f"src_{content_hash[:12]}"
        added_at = _now_iso()
        self._conn.execute(
            """
            INSERT INTO sources (source_id, title, url, author, published_year, trust_tier, content_hash, added_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (source_id, title.strip(), url.strip(), author.strip(), int(published_year), trust_tier, content_hash, added_at),
        )
        self._conn.commit()
        return SourceRecord(
            source_id=source_id,
            title=title.strip(),
            url=url.strip(),
            author=author.strip(),
            published_year=int(published_year),
            trust_tier=trust_tier,
            content_hash=content_hash,
            added_at=added_at,
        )

    def add_claim(self, project: str, statement: str) -> ClaimRecord:
        """Record a research claim under a project."""
        if not project.strip() or not statement.strip():
            raise ValueError("Project and statement must be non-empty.")
        claim_hash = _sha256_text(f"{project.strip().lower()}|{statement.strip()}")
        claim_id = f"clm_{claim_hash[:12]}"
        created_at = _now_iso()
        self._conn.execute(
            """
            INSERT OR IGNORE INTO claims (claim_id, project, statement, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (claim_id, project.strip(), statement.strip(), created_at),
        )
        self._conn.commit()
        row = self._conn.execute("SELECT * FROM claims WHERE claim_id = ?", (claim_id,)).fetchone()
        return ClaimRecord(**dict(row))

    def link_citation(
        self,
        claim_id: str,
        source_id: str,
        stance: str = "supports",
        excerpt: str = "",
    ) -> None:
        """Attach a source to a claim with a verification stance."""
        if stance not in VALID_STANCES:
            raise ValueError(f"Invalid stance '{stance}'; expected one of {VALID_STANCES}.")
        self._conn.execute(
            """
            INSERT INTO claim_citations (claim_id, source_id, stance, excerpt)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(claim_id, source_id) DO UPDATE SET
                stance = excluded.stance,
                excerpt = excluded.excerpt
            """,
            (claim_id, source_id, stance, excerpt.strip()),
        )
        self._conn.commit()

    def list_project_sources(self, project: str) -> List[SourceRecord]:
        """Return deduplicated sources cited by claims in a project, sorted by year desc then title."""
        rows = self._conn.execute(
            """
            SELECT DISTINCT s.*
            FROM sources s
            JOIN claim_citations cc ON cc.source_id = s.source_id
            JOIN claims c ON c.claim_id = cc.claim_id
            WHERE c.project = ?
            ORDER BY s.published_year DESC, s.title ASC
            """,
            (project.strip(),),
        ).fetchall()
        return [SourceRecord(**dict(r)) for r in rows]

    def audit_project_citations(self, project: str) -> CitationAuditReport:
        """Audit all claims in a project for uncited, unverified-only, or contradicted statements."""
        claim_rows = self._conn.execute(
            "SELECT claim_id FROM claims WHERE project = ? ORDER BY created_at ASC",
            (project.strip(),),
        ).fetchall()

        total_claims = len(claim_rows)
        if total_claims == 0:
            return CitationAuditReport(project=project.strip(), total_claims=0, citation_integrity_score=100)

        uncited: List[str] = []
        weak_only: List[str] = []
        contradicted: List[str] = []

        for row in claim_rows:
            cid = row["claim_id"]
            links = self._conn.execute(
                """
                SELECT cc.stance, s.trust_tier
                FROM claim_citations cc
                JOIN sources s ON s.source_id = cc.source_id
                WHERE cc.claim_id = ?
                """,
                (cid,),
            ).fetchall()

            if not links:
                uncited.append(cid)
                continue

            stances = {r["stance"] for r in links}
            tiers = {r["trust_tier"] for r in links}

            if "contradicts" in stances:
                contradicted.append(cid)
            if tiers == {"unverified"}:
                weak_only.append(cid)

        # Deterministic integrity score (0-100)
        penalty = (
            (len(uncited) * 30)
            + (len(contradicted) * 20)
            + (len(weak_only) * 15)
        )
        score = max(0, min(100, round(100 - (penalty / total_claims))))

        return CitationAuditReport(
            project=project.strip(),
            total_claims=total_claims,
            uncited_claim_ids=uncited,
            weak_only_claim_ids=weak_only,
            contradicted_claim_ids=contradicted,
            citation_integrity_score=score,
        )


def _make_bibtex_key(source: SourceRecord) -> str:
    surname = re.sub(r"[^a-zA-Z0-9]", "", source.author.split()[-1] if source.author.split() else "ref").lower()
    return f"{surname or 'ref'}{source.published_year}_{source.source_id[-6:]}"


def export_markdown_bibliography(sources: Sequence[SourceRecord]) -> str:
    """Export sources as a clean Markdown reference list."""
    if not sources:
        return "_No sources cited._\n"
    lines: List[str] = []
    for idx, src in enumerate(sources, start=1):
        lines.append(
            f"{idx}. **{src.author}** ({src.published_year}). [{src.title}]({src.url}) — `{src.trust_tier}`"
        )
    return "\n".join(lines) + "\n"


def export_bibtex(sources: Sequence[SourceRecord]) -> str:
    """Export sources as deterministic BibTeX @misc entries."""
    entries: List[str] = []
    for src in sources:
        key = _make_bibtex_key(src)
        safe_title = src.title.replace("{", "").replace("}", "")
        safe_author = src.author.replace("{", "").replace("}", "")
        entries.append(
            f"@misc{{{key},\n"
            f"  author = {{{safe_author}}},\n"
            f"  title = {{{safe_title}}},\n"
            f"  year = {{{src.published_year}}},\n"
            f"  howpublished = {{\\url{{{src.url}}}}},\n"
            f"  note = {{trust_tier: {src.trust_tier}}}\n"
            f"}}"
        )
    return "\n\n".join(entries) + ("\n" if entries else "")
