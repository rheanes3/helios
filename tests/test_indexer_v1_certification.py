from __future__ import annotations

from pathlib import Path

from fastapi import HTTPException
from fastapi.testclient import TestClient


def _configure_temp_state(indexer, tmp_path: Path) -> None:
    indexer.STATE_DIR = tmp_path / "state"
    indexer.CONFIG_PATH = indexer.STATE_DIR / "config.json"
    indexer.DB_PATH = indexer.STATE_DIR / "indexer.db"
    indexer.SCHED_STOP.set()
    indexer.SCHED_THREAD = None
    indexer.LAST_ACTIVITY["last_run_ts"] = None
    indexer.LAST_ACTIVITY["last_run_result"] = None
    indexer._RUNTIME["vec_status"] = "fallback_python"
    indexer._RUNTIME["vec_error"] = None
    indexer._RUNTIME["embed_dim"] = None
    indexer._RUNTIME["reranker_status"] = "heuristic_fallback"
    indexer._RUNTIME["reranker_error"] = None
    indexer._VEC_READY = True
    indexer._SQLITE_VEC = None
    indexer._ensure_state()
    indexer._init_db()


def test_runtime_service_uses_indexer_adapter_boundary() -> None:
    project_root = Path(__file__).resolve().parent.parent
    runtime_source = (project_root / "aster" / "runtime_service.py").read_text(encoding="utf-8")
    adapter_source = (project_root / "aster" / "engine" / "adapters" / "http_indexer_retrieval_adapter.py").read_text(encoding="utf-8")

    assert "HttpIndexerRetrievalAdapter" in runtime_source
    assert "self.retrieval_service.register_adapter(HttpIndexerRetrievalAdapter" in runtime_source
    assert "requests.post(" in adapter_source


def test_reindex_rolls_back_when_refresh_would_erase_existing_index(tmp_path, monkeypatch) -> None:
    import indexer

    _configure_temp_state(indexer, tmp_path)

    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "alpha.md").write_text("# Alpha\n\nhello helios indexer\n", encoding="utf-8")

    monkeypatch.setattr(indexer, "_embed_texts", lambda texts: [[0.1, 0.2] for _ in texts])

    indexer._add_path(str(docs))
    first = indexer._reindex()
    assert first["ok"] is True
    assert first["indexed_files"] == 1

    con = indexer._db()
    try:
        before_count = int(con.execute("SELECT COUNT(*) FROM files").fetchone()[0])
    finally:
        con.close()

    def _explode(_texts):
        raise HTTPException(status_code=500, detail="embedding backend unavailable")

    monkeypatch.setattr(indexer, "_embed_texts", _explode)
    second = indexer._reindex()

    assert second["ok"] is False
    assert second["rolled_back"] is True

    con = indexer._db()
    try:
        after_count = int(con.execute("SELECT COUNT(*) FROM files").fetchone()[0])
    finally:
        con.close()

    assert after_count == before_count == 1


def test_retrieve_response_has_stable_contract_fields(tmp_path, monkeypatch) -> None:
    import indexer

    _configure_temp_state(indexer, tmp_path)

    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "beta.md").write_text("# Beta\n\nHelios uses an indexer service for retrieval.\n", encoding="utf-8")

    monkeypatch.setattr(indexer, "_embed_texts", lambda texts: [[0.3, 0.4] for _ in texts])

    indexer._add_path(str(docs))
    result = indexer._reindex()
    assert result["ok"] is True

    payload = indexer._retrieve("indexer service", 3)
    assert payload["ok"] is True
    assert payload["retrieval_mode"] == "hybrid+rerank+compression"
    assert payload["query_used"] == "indexer service"
    assert payload["result_count"] >= 1
    assert payload["citations"][0]["text"]
    assert payload["citations"][0]["snippet"]


def test_retrieve_endpoint_rejects_empty_query() -> None:
    import indexer

    client = TestClient(indexer.app)
    response = client.post("/retrieve", json={"query": "   ", "k": 3})
    assert response.status_code == 422
