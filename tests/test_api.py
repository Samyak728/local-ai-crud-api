"""Automated API tests covering CRUD lifecycle, /ai/ask persistence, and error handling."""

from collections.abc import Generator
from pathlib import Path
import sys

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session, sessionmaker

# Ensure repository root is importable when invoked directly
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.database import Base, build_engine, get_db
from app.main import app
from app.services.ollama import (
    OllamaAnswer,
    OllamaConnectionError,
    OllamaModelNotFoundError,
    OllamaTimeoutError,
    get_ollama_client,
)


class FakeOllamaClient:
    """Controllable stub standing in for a local Ollama server during tests."""

    def __init__(
        self,
        *,
        answer: str = "FastAPI is a modern Python web framework.",
        model: str = "llama3.2:3b",
        latency_ms: int = 42,
        error: Exception | None = None,
        health: dict | None = None,
    ) -> None:
        self.answer = answer
        self.model = model
        self.latency_ms = latency_ms
        self.error = error
        self.health = health or {
            "status": "ok",
            "base_url": "http://127.0.0.1:11434",
            "configured_model": model,
            "available_models": [model],
            "detail": None,
        }
        self.calls: list[dict] = []

    async def ask(
        self,
        question: str,
        *,
        model: str | None = None,
        system_prompt: str | None = None,
    ) -> OllamaAnswer:
        self.calls.append(
            {"question": question, "model": model, "system_prompt": system_prompt}
        )
        if self.error is not None:
            raise self.error
        return OllamaAnswer(
            answer=self.answer,
            model=model or self.model,
            latency_ms=self.latency_ms,
        )

    async def check_health(self) -> dict:
        return self.health


@pytest.fixture()
def client_and_ollama(tmp_path: Path) -> Generator[tuple[TestClient, FakeOllamaClient], None, None]:
    db_file = tmp_path / "test.db"
    test_engine = build_engine(f"sqlite:///{db_file}")
    TestingSessionLocal = sessionmaker(
        bind=test_engine, autocommit=False, autoflush=False, class_=Session
    )
    Base.metadata.create_all(bind=test_engine)

    fake_ollama = FakeOllamaClient()

    def override_get_db() -> Generator[Session, None, None]:
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    def override_get_ollama() -> FakeOllamaClient:
        return fake_ollama

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_ollama_client] = override_get_ollama

    try:
        with TestClient(app) as client:
            yield client, fake_ollama
    finally:
        app.dependency_overrides.clear()
        test_engine.dispose()


def test_root_and_health_ok(client_and_ollama: tuple[TestClient, FakeOllamaClient]) -> None:
    client, _ = client_and_ollama

    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert root_resp.json()["ai_ask"] == "/ai/ask"

    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    body = health_resp.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["ollama"]["status"] == "ok"


def test_health_degraded_when_ollama_unreachable(
    client_and_ollama: tuple[TestClient, FakeOllamaClient],
) -> None:
    client, fake_ollama = client_and_ollama
    fake_ollama.health = {
        "status": "unreachable",
        "base_url": "http://127.0.0.1:11434",
        "configured_model": "llama3.2:3b",
        "available_models": [],
        "detail": "Connection refused",
    }

    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["database"] == "ok"
    assert body["ollama"]["status"] == "unreachable"


def test_crud_lifecycle(client_and_ollama: tuple[TestClient, FakeOllamaClient]) -> None:
    client, _ = client_and_ollama

    # Create
    create_resp = client.post(
        "/records",
        json={
            "record_type": "task",
            "title": "Pull Llama model",
            "content": "Run ollama pull llama3.2:3b on the server",
            "is_completed": False,
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    record_id = created["id"]
    assert created["record_type"] == "task"
    assert created["is_completed"] is False

    # Read single
    get_resp = client.get(f"/records/{record_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["title"] == "Pull Llama model"

    # Update
    put_resp = client.put(
        f"/records/{record_id}",
        json={"is_completed": True, "title": "Pull Llama 3.2 model"},
    )
    assert put_resp.status_code == 200
    updated = put_resp.json()
    assert updated["is_completed"] is True
    assert updated["title"] == "Pull Llama 3.2 model"

    # List
    list_resp = client.get("/records")
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 1
    assert list_resp.json()["items"][0]["id"] == record_id

    # Delete
    del_resp = client.delete(f"/records/{record_id}")
    assert del_resp.status_code == 204

    # Verify deleted
    missing_resp = client.get(f"/records/{record_id}")
    assert missing_resp.status_code == 404


def test_filtering_search_and_validation(
    client_and_ollama: tuple[TestClient, FakeOllamaClient],
) -> None:
    client, _ = client_and_ollama

    client.post("/records", json={"record_type": "note", "title": "Linux tips", "content": "Use journalctl -f"})
    client.post(
        "/records",
        json={"record_type": "task", "title": "Write service unit", "content": "Enable systemd", "is_completed": False},
    )
    client.post(
        "/records",
        json={"record_type": "task", "title": "Test restart", "content": "Send SIGKILL", "is_completed": True},
    )

    tasks_resp = client.get("/records", params={"record_type": "task"})
    assert tasks_resp.status_code == 200
    assert tasks_resp.json()["total"] == 2

    open_tasks = client.get("/records", params={"record_type": "task", "is_completed": False})
    assert open_tasks.status_code == 200
    assert open_tasks.json()["total"] == 1
    assert open_tasks.json()["items"][0]["title"] == "Write service unit"

    search_resp = client.get("/records", params={"q": "journalctl"})
    assert search_resp.status_code == 200
    assert search_resp.json()["total"] == 1
    assert search_resp.json()["items"][0]["title"] == "Linux tips"

    page_resp = client.get("/records", params={"limit": 2, "offset": 1})
    assert page_resp.status_code == 200
    assert page_resp.json()["total"] == 3
    assert len(page_resp.json()["items"]) == 2

    empty_update = client.put("/records/1", json={})
    assert empty_update.status_code == 422


def test_ai_ask_persists_qa_and_appears_in_history(
    client_and_ollama: tuple[TestClient, FakeOllamaClient],
) -> None:
    client, fake_ollama = client_and_ollama
    fake_ollama.answer = "systemd manages background services and restarts them on crash."

    ask_resp = client.post(
        "/ai/ask",
        json={
            "question": "What does systemd do on Linux?",
            "model": "llama3.2:3b",
            "system_prompt": "Answer in one sentence.",
        },
    )
    assert ask_resp.status_code == 201
    body = ask_resp.json()
    assert body["answer"] == fake_ollama.answer
    assert body["model"] == "llama3.2:3b"
    assert body["latency_ms"] == 42

    saved = body["record"]
    assert saved["record_type"] == "qa"
    assert saved["question"] == "What does systemd do on Linux?"
    assert saved["content"] == fake_ollama.answer
    assert saved["model_name"] == "llama3.2:3b"

    assert len(fake_ollama.calls) == 1
    assert fake_ollama.calls[0]["system_prompt"] == "Answer in one sentence."

    # Verify persisted in /ai/history and /records
    history_resp = client.get("/ai/history")
    assert history_resp.status_code == 200
    assert history_resp.json()["total"] == 1
    assert history_resp.json()["items"][0]["id"] == saved["id"]

    records_resp = client.get("/records", params={"record_type": "qa"})
    assert records_resp.status_code == 200
    assert records_resp.json()["total"] == 1


@pytest.mark.parametrize(
    ("error", "expected_status"),
    [
        (OllamaConnectionError("Could not reach Ollama"), 503),
        (OllamaModelNotFoundError("Model not pulled"), 503),
        (OllamaTimeoutError("Timed out"), 504),
    ],
)
def test_ai_ask_errors_do_not_pollute_db(
    client_and_ollama: tuple[TestClient, FakeOllamaClient],
    error: Exception,
    expected_status: int,
) -> None:
    client, fake_ollama = client_and_ollama
    fake_ollama.error = error

    resp = client.post("/ai/ask", json={"question": "Will this save?"})
    assert resp.status_code == expected_status

    history_resp = client.get("/ai/history")
    assert history_resp.status_code == 200
    assert history_resp.json()["total"] == 0


def test_ai_ask_rejects_blank_question(
    client_and_ollama: tuple[TestClient, FakeOllamaClient],
) -> None:
    client, fake_ollama = client_and_ollama
    resp = client.post("/ai/ask", json={"question": "   "})
    assert resp.status_code == 422
    assert fake_ollama.calls == []
