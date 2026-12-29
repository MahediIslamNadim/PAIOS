"""Integration tests for PAIOS Phase-1 API and specification corpus validator."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.main import create_app  # noqa: E402
from scripts.validate_docs import validate_repo_docs  # noqa: E402


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    db_file = tmp_path / "paios_test.db"
    application = create_app(db_path=db_file)
    with TestClient(application) as test_client:
        yield test_client


def test_health_endpoint_and_security_headers(client: TestClient) -> None:
    response = client.get("/api/v1/admin/health")
    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.headers["Cache-Control"] == "no-store"

    body = response.json()
    assert body["success"] is True
    assert body["error"] is None
    assert body["data"]["status"] == "ok"
    assert body["data"]["counts"] == {"subjects": 0, "notes": 0, "study_sessions": 0}


def test_subjects_crud_and_soft_delete(client: TestClient) -> None:
    create_res = client.post(
        "/api/v1/subjects",
        json={
            "name": "Embedded Flight Control",
            "description": "PID loops, IMU fusion, and STM32 firmware",
            "color": "#1E88E5",
            "category": "engineering",
            "priority": 1,
        },
    )
    assert create_res.status_code == 201
    subject = create_res.json()["data"]
    subject_id = subject["id"]
    assert subject["name"] == "Embedded Flight Control"
    assert subject["status"] == "active"

    list_res = client.get("/api/v1/subjects")
    assert list_res.status_code == 200
    assert list_res.json()["meta"]["total"] == 1

    update_res = client.put(
        f"/api/v1/subjects/{subject_id}",
        json={"priority": 2, "status": "paused"},
    )
    assert update_res.status_code == 200
    assert update_res.json()["data"]["priority"] == 2
    assert update_res.json()["data"]["status"] == "paused"

    del_res = client.delete(f"/api/v1/subjects/{subject_id}")
    assert del_res.status_code == 200
    assert del_res.json()["data"]["deleted"] is True

    get_deleted = client.get(f"/api/v1/subjects/{subject_id}")
    assert get_deleted.status_code == 404
    assert get_deleted.json()["success"] is False
    assert get_deleted.json()["error"]["code"] == 404


def test_notes_crud_search_and_metrics(client: TestClient) -> None:
    subject_id = client.post(
        "/api/v1/subjects", json={"name": "AI Runtime"}
    ).json()["data"]["id"]

    note_res = client.post(
        "/api/v1/notes",
        json={
            "subject_id": subject_id,
            "title": "Local Ollama Quantization",
            "content": "# GGUF Notes\nQ4_K_M balances **speed** and quality.",
            "tags": ["ollama", "quantization", "  "],
            "importance": 5,
        },
    )
    assert note_res.status_code == 201
    note = note_res.json()["data"]
    assert note["tags"] == ["ollama", "quantization"]
    assert note["word_count"] == 7
    assert note["character_count"] > 0

    search_res = client.get("/api/v1/notes", params={"q": "Quantization"})
    assert search_res.status_code == 200
    assert search_res.json()["meta"]["total"] == 1

    update_res = client.put(
        f"/api/v1/notes/{note['id']}",
        json={"is_favorite": True, "importance": 4},
    )
    assert update_res.status_code == 200
    assert update_res.json()["data"]["is_favorite"] is True

    del_res = client.delete(f"/api/v1/notes/{note['id']}")
    assert del_res.status_code == 200
    assert client.get("/api/v1/notes").json()["meta"]["total"] == 0


def test_study_session_rolls_up_subject_time(client: TestClient) -> None:
    subject_id = client.post(
        "/api/v1/subjects", json={"name": "Cybersecurity Red Teaming"}
    ).json()["data"]["id"]

    session_res = client.post(
        "/api/v1/study-sessions",
        json={
            "subject_id": subject_id,
            "session_type": "focused",
            "duration_seconds": 2700,
            "focus_score": 92,
            "energy_level": 4,
            "tags": ["jwt", "auth"],
        },
    )
    assert session_res.status_code == 201
    assert session_res.json()["data"]["effective_duration_seconds"] == 2700

    subject_after = client.get(f"/api/v1/subjects/{subject_id}").json()["data"]
    assert subject_after["total_study_time_seconds"] == 2700
    assert subject_after["last_studied_at"] is not None

    list_sessions = client.get("/api/v1/study-sessions", params={"subject_id": subject_id})
    assert list_sessions.status_code == 200
    assert list_sessions.json()["meta"]["total"] == 1


def test_validation_and_missing_subject_errors_use_envelope(client: TestClient) -> None:
    bad_subject = client.post("/api/v1/subjects", json={"name": "   "})
    assert bad_subject.status_code == 422
    assert bad_subject.json()["success"] is False
    assert bad_subject.json()["error"]["code"] == 422

    missing_fk = client.post(
        "/api/v1/study-sessions",
        json={"subject_id": "nonexistent-uuid", "duration_seconds": 600},
    )
    assert missing_fk.status_code == 404
    assert missing_fk.json()["success"] is False


def test_repository_specification_docs_are_valid() -> None:
    report = validate_repo_docs(REPO_ROOT)
    assert report["passed"] is True, f"Spec doc validation errors: {report['errors']}"
    assert report["files_checked"] >= 129
