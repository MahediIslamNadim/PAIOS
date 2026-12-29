"""PAIOS Phase-1 FastAPI application (Core Health + Learning System CRUD)."""

from __future__ import annotations

import json
import re
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from .db import get_connection, init_db, serialize_row, utc_now_iso
from .models import (
    ApiEnvelope,
    NoteCreate,
    NoteUpdate,
    StudySessionCreate,
    SubjectCreate,
    SubjectUpdate,
)

MARKDOWN_MARKER_RE = re.compile(r"(^|\s)[#>*_~`]+|[*_~`]+(?=\s|$|[.,!?;:])|[\[\]()]")


def _to_plain_text(markdown_text: str) -> str:
    cleaned = MARKDOWN_MARKER_RE.sub(" ", markdown_text)
    return " ".join(cleaned.split())


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach defensive HTTP security headers to every API response."""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cache-Control", "no-store")
        return response


def create_app(db_path: str | Path | None = None) -> FastAPI:
    """Create a configured PAIOS Phase-1 FastAPI application instance."""

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        init_db(db_path)
        yield

    application = FastAPI(
        title="PAIOS Phase-1 Local-First API",
        version="0.1.0",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    application.add_middleware(SecurityHeadersMiddleware)

    @application.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=ApiEnvelope(
                success=False,
                data=None,
                meta=None,
                error={"code": exc.status_code, "message": str(exc.detail)},
            ).model_dump(),
        )

    @application.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        safe_details = jsonable_encoder(
            exc.errors(),
            custom_encoder={Exception: lambda err: str(err)},
        )
        return JSONResponse(
            status_code=422,
            content=ApiEnvelope(
                success=False,
                data=None,
                meta=None,
                error={"code": 422, "message": "Validation failed", "details": safe_details},
            ).model_dump(),
        )

    # ------------------------------------------------------------------
    # Admin / Health
    # ------------------------------------------------------------------
    @application.get("/api/v1/admin/health", response_model=ApiEnvelope)
    def health_check() -> ApiEnvelope:
        with get_connection(db_path) as conn:
            subjects_count = conn.execute(
                "SELECT COUNT(*) FROM subjects WHERE deleted_at IS NULL"
            ).fetchone()[0]
            notes_count = conn.execute(
                "SELECT COUNT(*) FROM notes WHERE deleted_at IS NULL"
            ).fetchone()[0]
            sessions_count = conn.execute(
                "SELECT COUNT(*) FROM study_sessions"
            ).fetchone()[0]

        return ApiEnvelope(
            success=True,
            data={
                "status": "ok",
                "service": "paios-phase1-api",
                "storage": "sqlite-wal",
                "counts": {
                    "subjects": subjects_count,
                    "notes": notes_count,
                    "study_sessions": sessions_count,
                },
            },
            meta={"timestamp": utc_now_iso()},
        )

    # ------------------------------------------------------------------
    # Learning Module: Subjects
    # ------------------------------------------------------------------
    @application.get("/api/v1/subjects", response_model=ApiEnvelope)
    def list_subjects(
        page: int = Query(default=1, ge=1),
        limit: int = Query(default=20, ge=1, le=100),
        status_filter: str | None = Query(default=None, alias="status"),
    ) -> ApiEnvelope:
        offset = (page - 1) * limit
        where_clauses = ["deleted_at IS NULL"]
        params: list[Any] = []
        if status_filter:
            where_clauses.append("status = ?")
            params.append(status_filter)

        where_sql = " AND ".join(where_clauses)
        with get_connection(db_path) as conn:
            total = conn.execute(
                f"SELECT COUNT(*) FROM subjects WHERE {where_sql}", params
            ).fetchone()[0]
            rows = conn.execute(
                f"SELECT * FROM subjects WHERE {where_sql} ORDER BY priority ASC, created_at DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()

        return ApiEnvelope(
            success=True,
            data=[serialize_row(row) for row in rows],
            meta={"page": page, "limit": limit, "total": total},
        )

    @application.post(
        "/api/v1/subjects",
        response_model=ApiEnvelope,
        status_code=status.HTTP_201_CREATED,
    )
    def create_subject(payload: SubjectCreate) -> ApiEnvelope:
        subject_id = str(uuid.uuid4())
        now = utc_now_iso()
        with get_connection(db_path) as conn:
            conn.execute(
                """
                INSERT INTO subjects (
                    id, name, description, icon, color, category, priority, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    subject_id,
                    payload.name,
                    payload.description,
                    payload.icon,
                    payload.color,
                    payload.category,
                    payload.priority,
                    now,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM subjects WHERE id = ?", (subject_id,)
            ).fetchone()

        return ApiEnvelope(success=True, data=serialize_row(row))

    @application.get("/api/v1/subjects/{subject_id}", response_model=ApiEnvelope)
    def get_subject(subject_id: str) -> ApiEnvelope:
        with get_connection(db_path) as conn:
            row = conn.execute(
                "SELECT * FROM subjects WHERE id = ? AND deleted_at IS NULL",
                (subject_id,),
            ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Subject not found")
        return ApiEnvelope(success=True, data=serialize_row(row))

    @application.put("/api/v1/subjects/{subject_id}", response_model=ApiEnvelope)
    def update_subject(subject_id: str, payload: SubjectUpdate) -> ApiEnvelope:
        updates = payload.model_dump(exclude_unset=True)
        with get_connection(db_path) as conn:
            existing = conn.execute(
                "SELECT * FROM subjects WHERE id = ? AND deleted_at IS NULL",
                (subject_id,),
            ).fetchone()
            if existing is None:
                raise HTTPException(status_code=404, detail="Subject not found")

            if updates:
                updates["updated_at"] = utc_now_iso()
                set_clause = ", ".join(f"{col} = ?" for col in updates)
                conn.execute(
                    f"UPDATE subjects SET {set_clause} WHERE id = ?",
                    [*updates.values(), subject_id],
                )
            row = conn.execute(
                "SELECT * FROM subjects WHERE id = ?", (subject_id,)
            ).fetchone()

        return ApiEnvelope(success=True, data=serialize_row(row))

    @application.delete("/api/v1/subjects/{subject_id}", response_model=ApiEnvelope)
    def delete_subject(subject_id: str) -> ApiEnvelope:
        now = utc_now_iso()
        with get_connection(db_path) as conn:
            cursor = conn.execute(
                "UPDATE subjects SET deleted_at = ?, updated_at = ? WHERE id = ? AND deleted_at IS NULL",
                (now, now, subject_id),
            )
            if cursor.rowcount == 0:
                raise HTTPException(status_code=404, detail="Subject not found")
        return ApiEnvelope(success=True, data={"id": subject_id, "deleted": True})

    # ------------------------------------------------------------------
    # Learning Module: Notes
    # ------------------------------------------------------------------
    @application.get("/api/v1/notes", response_model=ApiEnvelope)
    def list_notes(
        page: int = Query(default=1, ge=1),
        limit: int = Query(default=20, ge=1, le=100),
        subject_id: str | None = None,
        q: str | None = Query(default=None, max_length=200),
    ) -> ApiEnvelope:
        offset = (page - 1) * limit
        where_clauses = ["deleted_at IS NULL"]
        params: list[Any] = []
        if subject_id:
            where_clauses.append("subject_id = ?")
            params.append(subject_id)
        if q and q.strip():
            like_pattern = f"%{q.strip()}%"
            where_clauses.append("(title LIKE ? OR plain_text_content LIKE ?)")
            params.extend([like_pattern, like_pattern])

        where_sql = " AND ".join(where_clauses)
        with get_connection(db_path) as conn:
            total = conn.execute(
                f"SELECT COUNT(*) FROM notes WHERE {where_sql}", params
            ).fetchone()[0]
            rows = conn.execute(
                f"SELECT * FROM notes WHERE {where_sql} ORDER BY updated_at DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()

        return ApiEnvelope(
            success=True,
            data=[
                serialize_row(
                    row,
                    json_fields=("tags",),
                    bool_fields=("is_archived", "is_favorite"),
                )
                for row in rows
            ],
            meta={"page": page, "limit": limit, "total": total},
        )

    @application.post(
        "/api/v1/notes",
        response_model=ApiEnvelope,
        status_code=status.HTTP_201_CREATED,
    )
    def create_note(payload: NoteCreate) -> ApiEnvelope:
        note_id = str(uuid.uuid4())
        now = utc_now_iso()
        plain = _to_plain_text(payload.content)
        word_count = len(plain.split()) if plain else 0
        char_count = len(payload.content)

        with get_connection(db_path) as conn:
            if payload.subject_id is not None:
                subject = conn.execute(
                    "SELECT id FROM subjects WHERE id = ? AND deleted_at IS NULL",
                    (payload.subject_id,),
                ).fetchone()
                if subject is None:
                    raise HTTPException(status_code=404, detail="Referenced subject not found")

            conn.execute(
                """
                INSERT INTO notes (
                    id, subject_id, note_type, title, content, plain_text_content,
                    tags, importance, character_count, word_count, source_url,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    note_id,
                    payload.subject_id,
                    payload.note_type,
                    payload.title,
                    payload.content,
                    plain,
                    json.dumps(payload.tags),
                    payload.importance,
                    char_count,
                    word_count,
                    payload.source_url,
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()

        return ApiEnvelope(
            success=True,
            data=serialize_row(
                row,
                json_fields=("tags",),
                bool_fields=("is_archived", "is_favorite"),
            ),
        )

    @application.put("/api/v1/notes/{note_id}", response_model=ApiEnvelope)
    def update_note(note_id: str, payload: NoteUpdate) -> ApiEnvelope:
        updates = payload.model_dump(exclude_unset=True)
        with get_connection(db_path) as conn:
            existing = conn.execute(
                "SELECT * FROM notes WHERE id = ? AND deleted_at IS NULL",
                (note_id,),
            ).fetchone()
            if existing is None:
                raise HTTPException(status_code=404, detail="Note not found")

            if "subject_id" in updates and updates["subject_id"] is not None:
                subject = conn.execute(
                    "SELECT id FROM subjects WHERE id = ? AND deleted_at IS NULL",
                    (updates["subject_id"],),
                ).fetchone()
                if subject is None:
                    raise HTTPException(status_code=404, detail="Referenced subject not found")

            if "content" in updates and updates["content"] is not None:
                plain = _to_plain_text(updates["content"])
                updates["plain_text_content"] = plain
                updates["word_count"] = len(plain.split()) if plain else 0
                updates["character_count"] = len(updates["content"])

            if "tags" in updates and updates["tags"] is not None:
                updates["tags"] = json.dumps(
                    [tag.strip() for tag in updates["tags"] if tag.strip()]
                )

            if "is_archived" in updates and updates["is_archived"] is not None:
                updates["is_archived"] = int(updates["is_archived"])
            if "is_favorite" in updates and updates["is_favorite"] is not None:
                updates["is_favorite"] = int(updates["is_favorite"])

            if updates:
                updates["updated_at"] = utc_now_iso()
                set_clause = ", ".join(f"{col} = ?" for col in updates)
                conn.execute(
                    f"UPDATE notes SET {set_clause} WHERE id = ?",
                    [*updates.values(), note_id],
                )
            row = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()

        return ApiEnvelope(
            success=True,
            data=serialize_row(
                row,
                json_fields=("tags",),
                bool_fields=("is_archived", "is_favorite"),
            ),
        )

    @application.delete("/api/v1/notes/{note_id}", response_model=ApiEnvelope)
    def delete_note(note_id: str) -> ApiEnvelope:
        now = utc_now_iso()
        with get_connection(db_path) as conn:
            cursor = conn.execute(
                "UPDATE notes SET deleted_at = ?, updated_at = ? WHERE id = ? AND deleted_at IS NULL",
                (now, now, note_id),
            )
            if cursor.rowcount == 0:
                raise HTTPException(status_code=404, detail="Note not found")
        return ApiEnvelope(success=True, data={"id": note_id, "deleted": True})

    # ------------------------------------------------------------------
    # Learning Module: Study Sessions
    # ------------------------------------------------------------------
    @application.get("/api/v1/study-sessions", response_model=ApiEnvelope)
    def list_study_sessions(
        page: int = Query(default=1, ge=1),
        limit: int = Query(default=20, ge=1, le=100),
        subject_id: str | None = None,
    ) -> ApiEnvelope:
        offset = (page - 1) * limit
        where_clauses: list[str] = []
        params: list[Any] = []
        if subject_id:
            where_clauses.append("subject_id = ?")
            params.append(subject_id)

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
        with get_connection(db_path) as conn:
            total = conn.execute(
                f"SELECT COUNT(*) FROM study_sessions {where_sql}", params
            ).fetchone()[0]
            rows = conn.execute(
                f"SELECT * FROM study_sessions {where_sql} ORDER BY start_time DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()

        return ApiEnvelope(
            success=True,
            data=[serialize_row(row, json_fields=("tags",)) for row in rows],
            meta={"page": page, "limit": limit, "total": total},
        )

    @application.post(
        "/api/v1/study-sessions",
        response_model=ApiEnvelope,
        status_code=status.HTTP_201_CREATED,
    )
    def create_study_session(payload: StudySessionCreate) -> ApiEnvelope:
        session_id = str(uuid.uuid4())
        now = utc_now_iso()
        start_time = payload.start_time or now
        effective_duration = (
            payload.effective_duration_seconds
            if payload.effective_duration_seconds is not None
            else payload.duration_seconds
        )

        with get_connection(db_path) as conn:
            subject = conn.execute(
                "SELECT id FROM subjects WHERE id = ? AND deleted_at IS NULL",
                (payload.subject_id,),
            ).fetchone()
            if subject is None:
                raise HTTPException(status_code=404, detail="Referenced subject not found")

            conn.execute(
                """
                INSERT INTO study_sessions (
                    id, subject_id, session_type, start_time, end_time,
                    duration_seconds, effective_duration_seconds, focus_score,
                    energy_level, note_count, tags, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    payload.subject_id,
                    payload.session_type,
                    start_time,
                    payload.end_time,
                    payload.duration_seconds,
                    effective_duration,
                    payload.focus_score,
                    payload.energy_level,
                    payload.note_count,
                    json.dumps(payload.tags),
                    payload.status,
                    now,
                ),
            )
            conn.execute(
                """
                UPDATE subjects
                SET total_study_time_seconds = total_study_time_seconds + ?,
                    last_studied_at = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (payload.duration_seconds, now, now, payload.subject_id),
            )
            row = conn.execute(
                "SELECT * FROM study_sessions WHERE id = ?", (session_id,)
            ).fetchone()

        return ApiEnvelope(
            success=True,
            data=serialize_row(row, json_fields=("tags",)),
        )

    return application


app = create_app()
