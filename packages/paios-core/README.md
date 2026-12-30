# PAIOS Core Engine (`paios-core`)

Zero-dependency, local-first Python core library implementing foundational domain engines specified in the **PAIOS (Personal AI Operating System)** architecture:

- **SM-2 Spaced Repetition Scheduler** (`paios_core.spaced_repetition`) — aligns with the `revision_items` and `flashcards` tables in [`16-Database-Schema.md`](../../16-Database-Schema.md).
- **Local-First Knowledge Graph Store** (`paios_core.knowledge_graph`) — SQLite (WAL) implementation of `knowledge_graph_edges` supporting weighted directed/undirected traversal, BFS shortest paths, and k-hop subgraphs for AI context retrieval.
- **Tamper-Evident Audit Log Chain** (`paios_core.audit_chain`) — append-only SHA-256 hash-chained `audit_log` matching `16-Database-Schema.md` (`checksum VARCHAR(64)`), capable of detecting post-hoc modification or deletion of audit entries.

## Quickstart

Requires Python 3.10+ (standard library only, no third-party packages required).

```python
from datetime import date
from paios_core import AuditLogChain, KnowledgeGraphStore, ReviewState, schedule_review

# 1. Spaced repetition review (SM-2)
state = ReviewState()
result = schedule_review(state, quality=5, review_date=date(2026, 12, 31))
print(result.next_review_date, result.interval_days, result.easiness_factor)

# 2. Knowledge graph traversal
kg = KnowledgeGraphStore("paios_kg.db")
kg.add_edge("note-1", "note", "subj-1", "subject", "belongs_to", weight=1.0)
print(kg.get_neighbors("note-1", "note"))

# 3. Tamper-evident audit log
audit = AuditLogChain("paios_audit.db")
audit.append_event(
    action_type="note.create",
    resource_type="note",
    resource_id="note-1",
    user_id="user-1",
    action_details={"title": "STM32 PID Tuning"},
)
print(audit.verify_chain())
```

## Running Tests

```bash
python3 -m unittest discover -s packages/paios-core/tests -v
```
