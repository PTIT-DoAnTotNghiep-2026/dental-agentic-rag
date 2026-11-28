"""Web app: khi khởi động, đồng bộ kho tri thức vào PostgreSQL trước khi dựng Tool 1, và Tool 1 đọc kho từ CSDL."""

import pytest

pytest.importorskip("fastapi")

from conftest import FakeAssets, FakeEmbedder, make_doc  # noqa: E402
from dental_rag import embedding, kb_store, llm, pipeline, tool2  # noqa: E402,F401  pipeline: import trước khi thay Tool2
from dental_rag import assets as assets_mod  # noqa: E402
from dental_rag.config import DISEASE_GROUPS  # noqa: E402
from dental_rag.pg_retriever import PgRetriever  # noqa: E402


class _Assets(FakeAssets):
    orchestrator_path = None

    def download(self):
        pass


@pytest.fixture
def pm():
    # import lúc chạy, không lúc thu thập: settings của web app đọc biến môi trường khi import, và
    # test_web_api.py đặt tài khoản admin của nó trước khi import web_app
    from web_app.backend.core import pipeline_manager
    return pipeline_manager


@pytest.fixture
def manager(monkeypatch, tmp_path, pg_conn, pg_dsn, pm):
    for name in ("MOCK_PIPELINE", "APP_MOCK_PIPELINE"):
        monkeypatch.delenv(name, raising=False)
    chunks = {g: [make_doc(f"{g}#{i}", f"đoạn {i} của nhóm {g}") for i in range(3)] for g in DISEASE_GROUPS}
    monkeypatch.setattr(assets_mod, "Assets", lambda *a, **k: _Assets(tmp_path, chunks))
    monkeypatch.setattr(embedding, "Embedder", FakeEmbedder)
    monkeypatch.setattr(llm, "ensure_ollama_model", lambda **k: object())
    monkeypatch.setattr(llm, "OllamaOrchestrator", lambda **k: object())
    monkeypatch.setattr(llm, "system_prompts", lambda a: {"route": "", "check": "", "answer": ""})
    monkeypatch.setattr(tool2, "Tool2", lambda *a, **k: object())
    monkeypatch.setattr(type(pm.settings), "database_url", property(lambda s: pg_dsn))
    monkeypatch.setattr(pm.settings, "E2E_EMBED_DEVICE", "cpu")
    m = pm.PipelineManager()
    monkeypatch.setattr(m, "check_ollama", lambda: True)
    return m


def test_initialize_syncs_knowledge_before_building_tool1(manager, monkeypatch, pg_conn):
    order = []
    sync, prepare = kb_store.sync_knowledge, PgRetriever.prepare
    monkeypatch.setattr(kb_store, "sync_knowledge", lambda *a, **k: order.append("sync") or sync(*a, **k))
    monkeypatch.setattr(PgRetriever, "prepare", lambda self, *a: order.append("prepare") or prepare(self, *a))
    manager.initialize()
    assert order == ["sync", "prepare"]
    assert isinstance(manager.retriever, PgRetriever) and manager.qa_store is not None
    assert pg_conn.execute("SELECT count(*) FROM kb_sync_state").fetchone()[0] == len(DISEASE_GROUPS)


def test_db_error_stops_app(manager, monkeypatch, pm):
    monkeypatch.setattr(type(pm.settings), "database_url",
                        property(lambda s: "postgresql://postgres:x@127.0.0.1:1/none"))
    with pytest.raises(RuntimeError, match=r"pipeline thật \((OperationalError|ConnectionTimeout)"):
        manager.initialize()
    assert not manager.mock_mode
