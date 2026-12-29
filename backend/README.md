# PAIOS Phase-1 Local-First Backend Starter

A lightweight, runnable Phase-1 prototype of the **PAIOS Core & Learning System API**, aligned with:

- [16-Database-Schema.md](../16-Database-Schema.md) — UUID v4 primary keys, UTC timestamps, soft deletes (`deleted_at`), `subjects`, `notes`, and `study_sessions` tables.
- [17-API-Architecture.md](../17-API-Architecture.md) — `/api/v1` versioned REST endpoints and standard `{ success, data, meta, error }` response envelope.
- [19-Backend-Architecture.md](../19-Backend-Architecture.md) — OpenAPI documentation served at `/api/docs`.

Uses **SQLite in WAL mode** so contributors can run and test the API locally with zero external database setup before migrating to PostgreSQL + NestJS.

## Quickstart

```bash
pip install -r backend/requirements.txt
uvicorn app.main:app --app-dir backend --reload
```

- OpenAPI Swagger UI: `http://127.0.0.1:8000/api/docs`
- Health check: `GET http://127.0.0.1:8000/api/v1/admin/health`
- Custom SQLite path: set `PAIOS_DB_PATH=/path/to/paios.db` (defaults to `backend/paios_local.db`).

## Running Tests & Spec Validation

```bash
# Run API & specification test suite
pytest -q backend/tests/test_api_and_docs.py

# Validate all PAIOS Markdown specification files and local cross-links
python3 scripts/validate_docs.py
```
