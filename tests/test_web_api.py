"""Bộ kiểm thử tự động cho Dental Agentic RAG Web API."""

import os
import sys
from pathlib import Path

import pytest

# Thiết lập đường dẫn import và môi trường chạy kiểm thử giả lập
PROJECT_ROOT = Path(__file__).resolve().parent.parent
os.environ["MOCK_PIPELINE"] = "1"
os.environ["APP_MOCK_PIPELINE"] = "true"

for p in [str(PROJECT_ROOT), str(PROJECT_ROOT / "system"), str(PROJECT_ROOT / "data_pipeline")]:
    if p not in sys.path:
        sys.path.insert(0, p)

from fastapi.testclient import TestClient
from web_app.backend.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_health_check(client: TestClient):
    """Kiểm tra GET /api/health trả về trạng thái hoạt động của hệ thống."""
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert "status" in data
    assert "gpu_available" in data
    assert "ollama_connected" in data
    assert "db_connected" in data


def test_static_spa_index(client: TestClient):
    """Kiểm tra GET / trả về tệp giao diện React SPA tĩnh đã được build sẵn."""
    response = client.get("/")
    assert response.status_code == 200
    assert "Dental Agentic RAG" in response.text
    assert "<div id=\"root\"></div>" in response.text


def test_feedback_submission(client: TestClient):
    """Kiểm tra POST /api/feedback lưu đánh giá chất lượng câu trả lời của người dùng."""
    payload = {
        "message_id": "test_msg_1",
        "query": "Sâu răng uống thuốc gì?",
        "rating": 5,
        "comment": "Rất hữu ích",
        "helpful": True,
    }
    response = client.post("/api/feedback", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data.get("success") is True


def test_chat_stream_sse(client: TestClient):
    """Kiểm tra POST /api/chat phát luồng sự kiện SSE đúng chuẩn từng bước Agent."""
    payload = {
        "query": "Tôi bị ê buốt răng khi uống nước lạnh",
        "topic_override": "e-buot",
        "mode": "expert",
    }
    with client.stream("POST", "/api/chat", json=payload) as response:
        assert response.status_code == 200
        assert "text/event-stream" in response.headers.get("content-type", "")

        events_received = []
        for line in response.iter_lines():
            if line.startswith("event:"):
                events_received.append(line.replace("event:", "").strip())

        # Kiểm tra đầy đủ các sự kiện trong vòng đời suy luận
        assert "queued" in events_received
        assert "route" in events_received
        assert "gather" in events_received
        assert "check" in events_received
        assert "final" in events_received
        assert "done" in events_received
