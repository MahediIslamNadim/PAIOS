"""Local-first SQLite Knowledge Graph engine aligned with PAIOS 16-Database-Schema.md.

Implements the `knowledge_graph_edges` table with indexes on source and target
nodes, weighted directed/undirected neighbor queries, BFS shortest-path search,
and k-hop subgraph extraction.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import uuid
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

KG_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS knowledge_graph_edges (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    source_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    target_type TEXT NOT NULL,
    relationship_type TEXT NOT NULL,
    weight REAL NOT NULL DEFAULT 1.0,
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_kg_source ON knowledge_graph_edges(source_id, source_type);
CREATE INDEX IF NOT EXISTS idx_kg_target ON knowledge_graph_edges(target_id, target_type);
CREATE UNIQUE INDEX IF NOT EXISTS idx_kg_unique_edge
    ON knowledge_graph_edges(source_id, source_type, target_id, target_type, relationship_type);
"""


@dataclass(frozen=True)
class NodeRef:
    """Typed identifier for a node in the PAIOS Knowledge Graph."""

    node_id: str
    node_type: str

    def __post_init__(self) -> None:
        if not self.node_id or not self.node_id.strip():
            raise ValueError("node_id must not be blank")
        if not self.node_type or not self.node_type.strip():
            raise ValueError("node_type must not be blank")


@dataclass(frozen=True)
class GraphEdge:
    """Typed representation of a row in `knowledge_graph_edges`."""

    id: str
    source_id: str
    source_type: str
    target_id: str
    target_type: str
    relationship_type: str
    weight: float
    metadata: dict[str, Any]
    created_at: str


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class KnowledgeGraphStore:
    """SQLite (WAL) persistence and traversal engine for `knowledge_graph_edges`."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.executescript(KG_SCHEMA_SQL)

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _row_to_edge(row: sqlite3.Row) -> GraphEdge:
        raw_meta = row["metadata"]
        try:
            parsed_meta = json.loads(raw_meta) if isinstance(raw_meta, str) else {}
        except json.JSONDecodeError:
            parsed_meta = {}
        return GraphEdge(
            id=row["id"],
            source_id=row["source_id"],
            source_type=row["source_type"],
            target_id=row["target_id"],
            target_type=row["target_type"],
            relationship_type=row["relationship_type"],
            weight=float(row["weight"]),
            metadata=parsed_meta,
            created_at=row["created_at"],
        )

    def add_edge(
        self,
        source_id: str,
        source_type: str,
        target_id: str,
        target_type: str,
        relationship_type: str,
        *,
        weight: float = 1.0,
        metadata: dict[str, Any] | None = None,
    ) -> GraphEdge:
        """Create or update a directed relationship edge between two typed nodes."""
        src = NodeRef(source_id.strip(), source_type.strip())
        dst = NodeRef(target_id.strip(), target_type.strip())
        rel = relationship_type.strip()
        if not rel:
            raise ValueError("relationship_type must not be blank")
        if src == dst:
            raise ValueError("self-referential edges are not allowed")
        if weight <= 0.0:
            raise ValueError("weight must be > 0")

        now = _utc_now_iso()
        edge_id = str(uuid.uuid4())
        encoded_meta = json.dumps(metadata or {}, sort_keys=True)

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO knowledge_graph_edges (
                    id, source_id, source_type, target_id, target_type,
                    relationship_type, weight, metadata, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_id, source_type, target_id, target_type, relationship_type)
                DO UPDATE SET weight = excluded.weight, metadata = excluded.metadata
                """,
                (
                    edge_id,
                    src.node_id,
                    src.node_type,
                    dst.node_id,
                    dst.node_type,
                    rel,
                    float(weight),
                    encoded_meta,
                    now,
                ),
            )
            row = conn.execute(
                """
                SELECT * FROM knowledge_graph_edges
                WHERE source_id = ? AND source_type = ?
                  AND target_id = ? AND target_type = ?
                  AND relationship_type = ?
                """,
                (src.node_id, src.node_type, dst.node_id, dst.node_type, rel),
            ).fetchone()
        return self._row_to_edge(row)

    def remove_edge(self, edge_id: str) -> bool:
        """Delete an edge by UUID. Returns True if a row was removed."""
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM knowledge_graph_edges WHERE id = ?", (edge_id,))
            return cursor.rowcount > 0

    def get_neighbors(
        self,
        node_id: str,
        node_type: str,
        *,
        direction: str = "outgoing",
        relationship_type: str | None = None,
        min_weight: float = 0.0,
    ) -> list[GraphEdge]:
        """Fetch edges adjacent to a node, optionally filtered by direction, type, and weight."""
        if direction not in {"outgoing", "incoming", "both"}:
            raise ValueError("direction must be 'outgoing', 'incoming', or 'both'")

        clauses: list[str] = ["weight >= ?"]
        params: list[Any] = [float(min_weight)]

        if direction == "outgoing":
            clauses.append("(source_id = ? AND source_type = ?)")
            params.extend([node_id, node_type])
        elif direction == "incoming":
            clauses.append("(target_id = ? AND target_type = ?)")
            params.extend([node_id, node_type])
        else:
            clauses.append("((source_id = ? AND source_type = ?) OR (target_id = ? AND target_type = ?))")
            params.extend([node_id, node_type, node_id, node_type])

        if relationship_type is not None:
            clauses.append("relationship_type = ?")
            params.append(relationship_type)

        where_sql = " AND ".join(clauses)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM knowledge_graph_edges WHERE {where_sql} ORDER BY weight DESC, created_at ASC",
                params,
            ).fetchall()
        return [self._row_to_edge(row) for row in rows]

    def shortest_path(
        self,
        start: NodeRef,
        goal: NodeRef,
        *,
        max_depth: int = 6,
        undirected: bool = False,
    ) -> list[NodeRef] | None:
        """Find the shortest hop path between two nodes using bounded BFS."""
        if max_depth < 1:
            raise ValueError("max_depth must be >= 1")
        if start == goal:
            return [start]

        direction = "both" if undirected else "outgoing"
        visited: set[NodeRef] = {start}
        queue: deque[tuple[NodeRef, list[NodeRef]]] = deque([(start, [start])])

        while queue:
            current, path = queue.popleft()
            if len(path) - 1 >= max_depth:
                continue

            for edge in self.get_neighbors(current.node_id, current.node_type, direction=direction):
                src_ref = NodeRef(edge.source_id, edge.source_type)
                dst_ref = NodeRef(edge.target_id, edge.target_type)
                neighbor = dst_ref if current == src_ref else src_ref

                if neighbor == goal:
                    return [*path, neighbor]
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append((neighbor, [*path, neighbor]))
        return None

    def subgraph(
        self,
        seed: NodeRef,
        *,
        hops: int = 1,
        undirected: bool = True,
    ) -> list[GraphEdge]:
        """Extract all edges within `hops` of the seed node."""
        if hops < 1:
            raise ValueError("hops must be >= 1")

        direction = "both" if undirected else "outgoing"
        visited_nodes: set[NodeRef] = {seed}
        frontier: set[NodeRef] = {seed}
        collected: dict[str, GraphEdge] = {}

        for _ in range(hops):
            next_frontier: set[NodeRef] = set()
            for node in frontier:
                for edge in self.get_neighbors(node.node_id, node.node_type, direction=direction):
                    collected[edge.id] = edge
                    for candidate in (
                        NodeRef(edge.source_id, edge.source_type),
                        NodeRef(edge.target_id, edge.target_type),
                    ):
                        if candidate not in visited_nodes:
                            visited_nodes.add(candidate)
                            next_frontier.add(candidate)
            frontier = next_frontier
            if not frontier:
                break

        return sorted(collected.values(), key=lambda e: (-e.weight, e.created_at, e.id))

    def stats(self) -> dict[str, int]:
        """Return edge count and distinct node count in the graph."""
        with self._connect() as conn:
            edge_count = conn.execute("SELECT COUNT(*) FROM knowledge_graph_edges").fetchone()[0]
            node_count = conn.execute(
                """
                SELECT COUNT(*) FROM (
                    SELECT source_id AS nid, source_type AS ntype FROM knowledge_graph_edges
                    UNION
                    SELECT target_id AS nid, target_type AS ntype FROM knowledge_graph_edges
                )
                """
            ).fetchone()[0]
        return {"edges": int(edge_count), "nodes": int(node_count)}
