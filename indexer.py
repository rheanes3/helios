from __future__ import annotations

from contextlib import asynccontextmanager
import json
import logging
import math
import os
import re
import sqlite3
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable

import requests
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, field_validator

APP_NAME = "aster-indexer"
DEFAULT_HOME = Path(os.environ.get("GNOME_AI_HOME", Path.home()))
STATE_DIR = Path(
    os.environ.get(
        "GNOME_AI_INDEXER_STATE_DIR",
        DEFAULT_HOME / ".local/state/gnome-ai-assistant/indexer",
    )
)
CONFIG_PATH = STATE_DIR / "config.json"
DB_PATH = STATE_DIR / "indexer.db"

SUPPORTED_EXTS = {
    ".txt", ".md", ".rst", ".py", ".json", ".yaml", ".yml", ".toml", ".ini", ".log", ".sh",
    ".c", ".cpp", ".h", ".java", ".js", ".ts", ".css", ".html", ".xml",
}

logging.basicConfig(
    level=os.environ.get("GNOME_AI_LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger(APP_NAME)


class PathAddRequest(BaseModel):
    path: str

    @field_validator("path")
    @classmethod
    def validate_path(cls, value: str) -> str:
        value = (value or "").strip()
        if not value:
            raise ValueError("path must not be empty")
        return value


class RetrieveRequest(BaseModel):
    query: str
    k: int = Field(default=5, ge=1, le=8)
    debug: bool = False

    @field_validator("query")
    @classmethod
    def validate_query(cls, value: str) -> str:
        value = (value or "").strip()
        if not value:
            raise ValueError("query must not be empty")
        return value


class SchedulerJobCreate(BaseModel):
    name: str
    schedule: str = Field(description="cron-like expression or @hourly/@daily/@weekly")
    enabled: bool = True
    max_files_per_run: int | None = None


class SchedulerJobUpdate(BaseModel):
    schedule: str | None = None
    enabled: bool | None = None
    max_files_per_run: int | None = None


class ConfigUpdate(BaseModel):
    chunk_chars: int | None = None
    chunk_overlap: int | None = None
    max_file_bytes: int | None = None
    scan_hidden: bool | None = None
    lexical_weight: float | None = None
    semantic_weight: float | None = None
    lexical_candidates: int | None = None
    semantic_candidates: int | None = None
    rerank_enabled: bool | None = None
    rerank_model: str | None = None
    rerank_top_n: int | None = None
    rerank_keep_k: int | None = None
    compression_enabled: bool | None = None
    compression_max_sentences: int | None = None
    embed_model: str | None = None
    ollama_url: str | None = None
    embedding_batch_size: int | None = None
    min_final_score: float | None = None
    dominance_threshold: float | None = None
    dominance_margin: float | None = None


class JobRunRequest(BaseModel):
    max_files_per_run: int | None = Field(default=None, ge=1)


class CitationModel(BaseModel):
    path: str
    chunk_id: int
    chunk_index: int
    title: str | None = None
    section: str | None = None
    start_char: int
    end_char: int
    score: float | None = None
    hybrid_score: float | None = None
    rerank_score: float | None = None
    lexical_score: float | None = None
    semantic_score: float | None = None
    text: str | None = None
    snippet: str | None = None


class RetrieveResponseModel(BaseModel):
    ok: bool
    citations: list[CitationModel] = Field(default_factory=list)
    context: str = ""
    compressed_context: str = ""
    full_context: str = ""
    timing_ms: int = 0
    retrieval_mode: str = "hybrid+rerank+compression"
    weights: dict[str, float] = Field(default_factory=dict)
    lexical_candidates: int = 0
    semantic_candidates: int = 0
    rerank_enabled: bool = False
    rerank_model: str | None = None
    embed_model: str | None = None
    vec_status: str | None = None
    reranker_status: str | None = None
    result_count: int = 0
    query_used: str = ""
    debug_candidates: list[CitationModel] | None = None


@dataclass
class Settings:
    chunk_chars: int = int(os.environ.get("GNOME_AI_CHUNK_CHARS", "1400"))
    chunk_overlap: int = int(os.environ.get("GNOME_AI_CHUNK_OVERLAP", "260"))
    max_file_bytes: int = int(os.environ.get("GNOME_AI_MAX_FILE_BYTES", "2000000"))
    scan_hidden: bool = os.environ.get("GNOME_AI_SCAN_HIDDEN", "0") == "1"

    lexical_weight: float = float(os.environ.get("GNOME_AI_LEXICAL_WEIGHT", "0.30"))
    semantic_weight: float = float(os.environ.get("GNOME_AI_SEMANTIC_WEIGHT", "0.70"))
    lexical_candidates: int = int(os.environ.get("GNOME_AI_LEXICAL_CANDIDATES", "24"))
    semantic_candidates: int = int(os.environ.get("GNOME_AI_SEMANTIC_CANDIDATES", "24"))

    rerank_enabled: bool = os.environ.get("GNOME_AI_RERANK_ENABLED", "1") != "0"
    rerank_model: str = os.environ.get("GNOME_AI_RERANK_MODEL", "BAAI/bge-reranker-base")
    rerank_top_n: int = int(os.environ.get("GNOME_AI_RERANK_TOP_N", "16"))
    rerank_keep_k: int = int(os.environ.get("GNOME_AI_RERANK_KEEP_K", "8"))

    compression_enabled: bool = os.environ.get("GNOME_AI_COMPRESSION_ENABLED", "1") != "0"
    compression_max_sentences: int = int(os.environ.get("GNOME_AI_COMPRESSION_MAX_SENTENCES", "8"))

    embed_model: str = os.environ.get("GNOME_AI_EMBED_MODEL", "nomic-embed-text")
    ollama_url: str = os.environ.get("GNOME_AI_OLLAMA_URL", "http://127.0.0.1:11434").strip()
    embedding_batch_size: int = int(os.environ.get("GNOME_AI_EMBED_BATCH", "16"))

    min_final_score: float = float(os.environ.get("GNOME_AI_MIN_FINAL_SCORE", "0.18"))
    dominance_threshold: float = float(os.environ.get("GNOME_AI_DOMINANCE_THRESHOLD", "0.88"))
    dominance_margin: float = float(os.environ.get("GNOME_AI_DOMINANCE_MARGIN", "0.20"))


SETTINGS = Settings()
SCHED_STOP = threading.Event()
SCHED_THREAD: threading.Thread | None = None
LAST_ACTIVITY: dict[str, Any] = {"last_run_ts": None, "last_run_result": None}
_RUNTIME: dict[str, Any] = {
    "vec_status": "uninitialized",
    "vec_error": None,
    "embed_dim": None,
    "reranker_status": "uninitialized",
    "reranker_error": None,
}

_VEC_LOCK = threading.Lock()
_VEC_READY = False
_SQLITE_VEC = None
_RERANKER = None
_RERANK_LOCK = threading.Lock()


def _ensure_state() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)


def _db() -> sqlite3.Connection:
    _ensure_state()
    con = sqlite3.connect(DB_PATH, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    return con


def _load_sqlite_vec() -> None:
    global _VEC_READY, _SQLITE_VEC
    if _VEC_READY:
        return
    with _VEC_LOCK:
        if _VEC_READY:
            return
        try:
            import sqlite_vec  # type: ignore
            _SQLITE_VEC = sqlite_vec
            _VEC_READY = True
            _RUNTIME["vec_status"] = "python_loaded"
            _RUNTIME["vec_error"] = None
        except Exception as exc:
            _RUNTIME["vec_status"] = "fallback_python"
            _RUNTIME["vec_error"] = str(exc)
            _SQLITE_VEC = None
            _VEC_READY = True
            log.warning("sqlite-vec not available; falling back to Python similarity: %s", exc)


def _init_db() -> None:
    _load_sqlite_vec()
    con = _db()
    try:
        if _SQLITE_VEC is not None:
            try:
                con.enable_load_extension(True)
            except Exception:
                pass
            try:
                _SQLITE_VEC.load(con)
                _RUNTIME["vec_status"] = "loaded"
                _RUNTIME["vec_error"] = None
            except Exception as exc:
                _RUNTIME["vec_status"] = "fallback_python"
                _RUNTIME["vec_error"] = str(exc)
                log.warning("sqlite-vec load failed; using fallback similarity: %s", exc)
            finally:
                try:
                    con.enable_load_extension(False)
                except Exception:
                    pass

        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS allowed_paths (
                id INTEGER PRIMARY KEY,
                path TEXT UNIQUE NOT NULL,
                created_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS files (
                id INTEGER PRIMARY KEY,
                path TEXT UNIQUE NOT NULL,
                mtime_ns INTEGER NOT NULL,
                size_bytes INTEGER NOT NULL,
                title TEXT,
                indexed_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS chunks (
                id INTEGER PRIMARY KEY,
                file_id INTEGER NOT NULL,
                chunk_index INTEGER NOT NULL,
                start_char INTEGER NOT NULL,
                end_char INTEGER NOT NULL,
                title TEXT,
                section TEXT,
                text TEXT NOT NULL,
                embed_text TEXT NOT NULL,
                FOREIGN KEY(file_id) REFERENCES files(id) ON DELETE CASCADE,
                UNIQUE(file_id, chunk_index)
            );

            CREATE TABLE IF NOT EXISTS chunk_embeddings (
                chunk_id INTEGER PRIMARY KEY,
                dim INTEGER NOT NULL,
                vector_json TEXT NOT NULL,
                FOREIGN KEY(chunk_id) REFERENCES chunks(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                schedule TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                max_files_per_run INTEGER,
                last_run_ts INTEGER,
                next_run_ts INTEGER,
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        con.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts
            USING fts5(
                title,
                section,
                text,
                path,
                chunk_id UNINDEXED,
                tokenize='porter unicode61'
            );
            """
        )
        con.commit()
    finally:
        con.close()


def _load_config() -> None:
    global SETTINGS
    _ensure_state()
    if CONFIG_PATH.exists():
        try:
            raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            defaults = asdict(Settings())
            SETTINGS = Settings(**{**defaults, **raw})
        except Exception as exc:
            log.warning("config load failed: %s", exc)


def _save_config() -> None:
    _ensure_state()
    CONFIG_PATH.write_text(json.dumps(asdict(SETTINGS), indent=2), encoding="utf-8")


def _allowed_paths() -> list[str]:
    con = _db()
    try:
        rows = con.execute("SELECT path FROM allowed_paths ORDER BY path").fetchall()
        return [str(r["path"]) for r in rows]
    finally:
        con.close()


def _list_documents(limit: int = 50) -> dict[str, Any]:
    limit = max(1, min(int(limit), 200))
    con = _db()
    try:
        rows = con.execute(
            """
            SELECT f.path, f.title, f.indexed_at, f.size_bytes, f.mtime_ns, COUNT(c.id) AS chunks
            FROM files f
            LEFT JOIN chunks c ON c.file_id = f.id
            GROUP BY f.id, f.path, f.title, f.indexed_at, f.size_bytes, f.mtime_ns
            ORDER BY f.path COLLATE NOCASE
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    finally:
        con.close()

    documents = []
    for row in rows:
        path = str(row["path"])
        documents.append(
            {
                "path": path,
                "name": Path(path).name,
                "title": row["title"] or Path(path).stem,
                "chunks": int(row["chunks"] or 0),
                "size_bytes": int(row["size_bytes"] or 0),
                "mtime_ns": int(row["mtime_ns"] or 0),
                "indexed_at": int(row["indexed_at"] or 0),
            }
        )

    return {
        "ok": True,
        "documents": documents,
        "document_count": len(documents),
        "allowed_paths": _allowed_paths(),
    }


def _add_path(raw: str) -> dict[str, Any]:
    p = Path(os.path.expanduser(os.path.expandvars(raw))).resolve()
    if not p.exists():
        raise HTTPException(status_code=400, detail=f"Path does not exist: {p}")
    if not os.access(str(p), os.R_OK):
        raise HTTPException(status_code=403, detail=f"Path is not readable: {p}")
    con = _db()
    try:
        con.execute(
            "INSERT OR IGNORE INTO allowed_paths(path, created_at) VALUES (?, ?)",
            (str(p), int(time.time())),
        )
        con.commit()
        return {"ok": True, "allowed_paths": _allowed_paths()}
    finally:
        con.close()


def _iter_files() -> Iterable[Path]:
    seen: set[str] = set()
    for root_raw in _allowed_paths():
        root = Path(root_raw)
        candidates = [root] if root.is_file() else root.rglob("*")
        for path in candidates:
            try:
                if not path.is_file():
                    continue
                if not SETTINGS.scan_hidden and any(part.startswith(".") for part in path.parts):
                    continue
                if path.suffix.lower() not in SUPPORTED_EXTS:
                    continue
                stat = path.stat()
                if stat.st_size > SETTINGS.max_file_bytes:
                    continue
                resolved = str(path.resolve())
                if resolved in seen:
                    continue
                seen.add(resolved)
                yield path.resolve()
            except Exception:
                continue


def _clean_text(text: str) -> str:
    text = (text or "").replace("\x00", "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _extract_title_and_sections(path: Path, text: str) -> tuple[str, list[tuple[int, str]]]:
    title = path.stem.replace("_", " ").replace("-", " ").strip() or path.name
    sections: list[tuple[int, str]] = [(0, title)]
    lines = text.splitlines()
    offset = 0
    for i, line in enumerate(lines):
        stripped = line.strip()
        if re.match(r"^#{1,6}\s+.+", stripped):
            sections.append((offset, re.sub(r"^#{1,6}\s+", "", stripped)))
        elif i + 1 < len(lines) and re.match(r"^[-=]{3,}\s*$", lines[i + 1].strip()) and stripped:
            sections.append((offset, stripped))
        offset += len(line) + 1
    return title, sorted({(pos, name[:160]) for pos, name in sections})


def _section_for_pos(sections: list[tuple[int, str]], pos: int) -> str:
    current = sections[0][1] if sections else ""
    for s_pos, s_name in sections:
        if s_pos <= pos:
            current = s_name
        else:
            break
    return current


def _find_boundary(text: str, ideal_end: int, max_end: int) -> int:
    if ideal_end >= len(text):
        return len(text)
    window = text[ideal_end:max_end]
    patterns = [
        r"\n#{1,6}\s",
        r"\n[a-zA-Z0-9 _-]+\n[-=]{3,}\n",
        r"\n\s*\n",
        r"(?<=[.!?])\s+\n",
        r"(?<=[.!?])\s+",
    ]
    best = None
    for pat in patterns:
        m = re.search(pat, window)
        if m:
            candidate = ideal_end + m.end()
            if best is None or candidate < best:
                best = candidate
    return best if best is not None else min(len(text), ideal_end)


def _chunk_text(path: Path, text: str) -> tuple[str, list[dict[str, Any]]]:
    cleaned = _clean_text(text)
    if not cleaned:
        return path.name, []
    title, sections = _extract_title_and_sections(path, cleaned)
    if len(cleaned) <= SETTINGS.chunk_chars:
        section = _section_for_pos(sections, 0)
        embed_text = f"Title: {title}\nSection: {section}\n\n{cleaned}"
        return title, [{
            "start": 0,
            "end": len(cleaned),
            "text": cleaned,
            "title": title,
            "section": section,
            "embed_text": embed_text,
        }]

    out: list[dict[str, Any]] = []
    step = max(1, SETTINGS.chunk_chars - SETTINGS.chunk_overlap)
    start = 0
    hard_limit_extra = max(220, SETTINGS.chunk_chars // 4)

    while start < len(cleaned):
        ideal_end = min(len(cleaned), start + SETTINGS.chunk_chars)
        max_end = min(len(cleaned), ideal_end + hard_limit_extra)
        end = _find_boundary(cleaned, ideal_end, max_end)
        if end <= start:
            end = min(len(cleaned), start + SETTINGS.chunk_chars)
        chunk_text = cleaned[start:end].strip()
        if chunk_text:
            section = _section_for_pos(sections, start)
            embed_text = f"Title: {title}\nSection: {section}\n\n{chunk_text}"
            out.append({
                "start": start,
                "end": end,
                "text": chunk_text,
                "title": title,
                "section": section,
                "embed_text": embed_text,
            })
        if end >= len(cleaned):
            break
        next_start = max(start + step, end - SETTINGS.chunk_overlap)
        start = end if next_start <= start else next_start

    return title, out


def _ollama_embed_call(text: str) -> list[float]:
    base = SETTINGS.ollama_url.rstrip("/")
    payloads = [
        (base + "/api/embed", {"model": SETTINGS.embed_model, "input": text}),
        (base + "/api/embeddings", {"model": SETTINGS.embed_model, "prompt": text}),
    ]
    last_error = "unknown embed failure"
    for url, payload in payloads:
        try:
            resp = requests.post(url, json=payload, timeout=120)
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data.get("embeddings"), list) and data["embeddings"]:
                vec = data["embeddings"][0]
            else:
                vec = data.get("embedding")
            if not isinstance(vec, list) or not vec:
                raise ValueError("missing embedding vector")
            return [float(x) for x in vec]
        except Exception as exc:
            last_error = str(exc)
            continue
    raise HTTPException(status_code=500, detail=f"Ollama embedding failed: {last_error}")


def _embed_texts(texts: list[str]) -> list[list[float]]:
    vectors = [_ollama_embed_call(text) for text in texts]
    if vectors:
        _RUNTIME["embed_dim"] = len(vectors[0])
    return vectors


def _maybe_load_reranker():
    global _RERANKER
    if not SETTINGS.rerank_enabled:
        _RUNTIME["reranker_status"] = "disabled"
        _RUNTIME["reranker_error"] = None
        return None
    if _RERANKER is not None:
        return _RERANKER
    with _RERANK_LOCK:
        if _RERANKER is not None:
            return _RERANKER
        try:
            from sentence_transformers import CrossEncoder  # type: ignore
            _RERANKER = CrossEncoder(SETTINGS.rerank_model)
            _RUNTIME["reranker_status"] = "loaded"
            _RUNTIME["reranker_error"] = None
        except Exception as exc:
            _RUNTIME["reranker_status"] = "heuristic_fallback"
            _RUNTIME["reranker_error"] = str(exc)
            _RERANKER = None
            log.warning("reranker unavailable; using heuristic fallback: %s", exc)
    return _RERANKER


def _serialize_vec(vector: list[float]) -> Any:
    if _SQLITE_VEC is not None and hasattr(_SQLITE_VEC, "serialize_float32"):
        try:
            return _SQLITE_VEC.serialize_float32(vector)
        except Exception:
            pass
    return json.dumps(vector)


def _ensure_vec_table(con: sqlite3.Connection, dim: int) -> None:
    existing = con.execute("SELECT value FROM meta WHERE key='embed_dim'").fetchone()
    existing_dim = int(existing["value"]) if existing else None
    if existing_dim and existing_dim != dim:
        con.execute("DROP TABLE IF EXISTS vec_chunks")
        con.execute("DELETE FROM meta WHERE key='embed_dim'")
    if _RUNTIME["vec_status"] == "loaded":
        try:
            con.execute(f"CREATE VIRTUAL TABLE IF NOT EXISTS vec_chunks USING vec0(embedding float[{dim}])")
            con.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES('embed_dim', ?)",
                (str(dim),),
            )
            _RUNTIME["embed_dim"] = dim
            return
        except Exception as exc:
            _RUNTIME["vec_status"] = "fallback_python"
            _RUNTIME["vec_error"] = str(exc)
            log.warning("vec table creation failed; falling back to Python similarity: %s", exc)
    con.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('embed_dim', ?)", (str(dim),))
    _RUNTIME["embed_dim"] = dim


def _count_indexed_files(con: sqlite3.Connection) -> int:
    return int(con.execute("SELECT COUNT(*) FROM files").fetchone()[0])


def _rebuild_indexes(con: sqlite3.Connection) -> None:
    con.execute("DELETE FROM chunk_embeddings")
    con.execute("DELETE FROM chunks_fts")
    con.execute("DELETE FROM chunks")
    con.execute("DELETE FROM files")
    try:
        con.execute("DELETE FROM vec_chunks")
    except Exception:
        pass


def _index_file_chunks(
    con: sqlite3.Connection,
    file_path: str,
    stat_size: int,
    stat_mtime_ns: int,
    indexed_at: int,
    title: str,
    chunks: list[dict[str, Any]],
) -> int:
    cur = con.execute(
        "INSERT INTO files(path, mtime_ns, size_bytes, title, indexed_at) VALUES (?, ?, ?, ?, ?)",
        (file_path, int(stat_mtime_ns), int(stat_size), title, indexed_at),
    )
    file_id = int(cur.lastrowid)
    vectors = _embed_texts([c["embed_text"] for c in chunks])
    if vectors:
        _ensure_vec_table(con, len(vectors[0]))

    for idx, (chunk, vector) in enumerate(zip(chunks, vectors)):
        cur = con.execute(
            """
            INSERT INTO chunks(file_id, chunk_index, start_char, end_char, title, section, text, embed_text)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                file_id,
                idx,
                chunk["start"],
                chunk["end"],
                chunk["title"],
                chunk["section"],
                chunk["text"],
                chunk["embed_text"],
            ),
        )
        chunk_id = int(cur.lastrowid)

        con.execute(
            "INSERT INTO chunks_fts(rowid, title, section, text, path, chunk_id) VALUES (?, ?, ?, ?, ?, ?)",
            (chunk_id, chunk["title"], chunk["section"], chunk["text"], file_path, chunk_id),
        )
        con.execute(
            "INSERT INTO chunk_embeddings(chunk_id, dim, vector_json) VALUES (?, ?, ?)",
            (chunk_id, len(vector), json.dumps(vector)),
        )
        if _RUNTIME["vec_status"] == "loaded":
            try:
                con.execute("INSERT OR REPLACE INTO vec_chunks(rowid, embedding) VALUES (?, ?)", (chunk_id, _serialize_vec(vector)))
            except Exception as exc:
                _RUNTIME["vec_status"] = "fallback_python"
                _RUNTIME["vec_error"] = str(exc)
                log.warning("vec insert failed; using Python similarity fallback: %s", exc)
    return len(chunks)


def _reindex(max_files: int | None = None) -> dict[str, Any]:
    _init_db()
    con = _db()
    indexed_files = 0
    indexed_chunks = 0
    skipped_files = 0
    previous_indexed_files = 0
    try:
        previous_indexed_files = _count_indexed_files(con)
        con.execute("BEGIN IMMEDIATE")
        _rebuild_indexes(con)
        now = int(time.time())
        for i, path in enumerate(_iter_files(), start=1):
            if max_files is not None and i > max_files:
                break
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
                stat = path.stat()
            except Exception:
                skipped_files += 1
                continue
            title, chunks = _chunk_text(path, text)
            if not chunks:
                skipped_files += 1
                continue
            try:
                chunk_count = _index_file_chunks(
                    con=con,
                    file_path=str(path),
                    stat_size=int(stat.st_size),
                    stat_mtime_ns=int(stat.st_mtime_ns),
                    indexed_at=now,
                    title=title,
                    chunks=chunks,
                )
                indexed_files += 1
                indexed_chunks += chunk_count
            except Exception as exc:
                log.warning("failed to index %s: %s", path, exc)
                skipped_files += 1
                continue

        if previous_indexed_files > 0 and indexed_files == 0 and skipped_files > 0:
            con.rollback()
            LAST_ACTIVITY["last_run_ts"] = int(time.time())
            LAST_ACTIVITY["last_run_result"] = {
                "indexed_files": previous_indexed_files,
                "indexed_chunks": None,
                "skipped_files": skipped_files,
                "embed_model": SETTINGS.embed_model,
                "vec_status": _RUNTIME["vec_status"],
                "reranker_status": _RUNTIME["reranker_status"],
                "rolled_back": True,
            }
            return {
                "ok": False,
                "indexed_files": previous_indexed_files,
                "indexed_chunks": None,
                "skipped_files": skipped_files,
                "allowed_paths": _allowed_paths(),
                "embed_model": SETTINGS.embed_model,
                "vec_status": _RUNTIME["vec_status"],
                "reranker_status": _RUNTIME["reranker_status"],
                "rolled_back": True,
                "detail": "Reindex produced no successfully indexed files; previous index preserved.",
            }

        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()

    LAST_ACTIVITY["last_run_ts"] = int(time.time())
    LAST_ACTIVITY["last_run_result"] = {
        "indexed_files": indexed_files,
        "indexed_chunks": indexed_chunks,
        "skipped_files": skipped_files,
        "embed_model": SETTINGS.embed_model,
        "vec_status": _RUNTIME["vec_status"],
        "reranker_status": _RUNTIME["reranker_status"],
        "rolled_back": False,
    }
    return {
        "ok": True,
        "indexed_files": indexed_files,
        "indexed_chunks": indexed_chunks,
        "skipped_files": skipped_files,
        "allowed_paths": _allowed_paths(),
        "embed_model": SETTINGS.embed_model,
        "vec_status": _RUNTIME["vec_status"],
        "reranker_status": _RUNTIME["reranker_status"],
        "rolled_back": False,
    }


def _tokenize_query(query: str) -> list[str]:
    return [t for t in re.findall(r"[a-zA-Z0-9_./:-]+", query.lower()) if len(t) >= 2]


def _fts_query(query: str) -> str:
    terms = _tokenize_query(query)
    if not terms:
        return ""
    return " OR ".join(f'"{t.replace(chr(34), " ")}"' for t in terms)


def _normalize_scores(raw: dict[int, float]) -> dict[int, float]:
    if not raw:
        return {}
    vals = list(raw.values())
    lo = min(vals)
    hi = max(vals)
    if abs(hi - lo) < 1e-9:
        return {k: 1.0 for k in raw}
    return {k: (v - lo) / (hi - lo) for k, v in raw.items()}


def _lexical_search(query: str, limit: int) -> dict[int, float]:
    fq = _fts_query(query)
    if not fq:
        return {}
    con = _db()
    try:
        rows = con.execute(
            """
            SELECT chunk_id, bm25(chunks_fts) AS score
            FROM chunks_fts
            WHERE chunks_fts MATCH ?
            ORDER BY score
            LIMIT ?
            """,
            (fq, int(limit)),
        ).fetchall()
    finally:
        con.close()
    out: dict[int, float] = {}
    for row in rows:
        out[int(row["chunk_id"])] = -float(row["score"])
    return out


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / (na * nb)


def _semantic_search(query: str, limit: int) -> dict[int, float]:
    query_vec = _embed_texts([query])[0]
    con = _db()
    try:
        if _RUNTIME["vec_status"] == "loaded":
            try:
                rows = con.execute(
                    "SELECT rowid, distance FROM vec_chunks WHERE embedding MATCH ? AND k = ?",
                    (_serialize_vec(query_vec), int(limit)),
                ).fetchall()
                return {int(r["rowid"]): 1.0 / (1.0 + float(r["distance"])) for r in rows}
            except Exception as exc:
                _RUNTIME["vec_status"] = "fallback_python"
                _RUNTIME["vec_error"] = str(exc)
                log.warning("vec query failed; switching to Python similarity: %s", exc)
        rows = con.execute("SELECT chunk_id, vector_json FROM chunk_embeddings").fetchall()
    finally:
        con.close()

    scores: list[tuple[int, float]] = []
    for row in rows:
        try:
            vec = json.loads(row["vector_json"])
            sim = _cosine_similarity(query_vec, vec)
            if sim > 0:
                scores.append((int(row["chunk_id"]), sim))
        except Exception:
            continue
    scores.sort(key=lambda x: x[1], reverse=True)
    return {chunk_id: score for chunk_id, score in scores[: max(1, int(limit))]}


def _merge_results(lexical_raw: dict[int, float], semantic_raw: dict[int, float]) -> list[tuple[int, float, float, float]]:
    lex = _normalize_scores(lexical_raw)
    sem = _normalize_scores(semantic_raw)
    combined_ids = set(lex) | set(sem)
    merged: list[tuple[int, float, float, float]] = []
    for chunk_id in combined_ids:
        lexical_score = lex.get(chunk_id, 0.0)
        semantic_score = sem.get(chunk_id, 0.0)
        final = lexical_score * SETTINGS.lexical_weight + semantic_score * SETTINGS.semantic_weight
        merged.append((chunk_id, final, lexical_score, semantic_score))
    merged.sort(key=lambda x: x[1], reverse=True)
    return merged


def _fetch_chunk_rows(chunk_ids: list[int]) -> dict[int, sqlite3.Row]:
    if not chunk_ids:
        return {}
    placeholders = ",".join("?" for _ in chunk_ids)
    con = _db()
    try:
        rows = con.execute(
            f"""
            SELECT c.id AS chunk_id, f.path, c.chunk_index, c.start_char, c.end_char, c.title, c.section, c.text, c.embed_text
            FROM chunks c
            JOIN files f ON f.id = c.file_id
            WHERE c.id IN ({placeholders})
            """,
            chunk_ids,
        ).fetchall()
        return {int(r["chunk_id"]): r for r in rows}
    finally:
        con.close()


def _token_overlap(query: str, text: str) -> float:
    q = set(_tokenize_query(query))
    if not q:
        return 0.0
    t = set(_tokenize_query(text))
    return len(q & t) / max(1, len(q))


def _rerank(query: str, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not candidates:
        return candidates
    model = _maybe_load_reranker()
    if model is not None:
        try:
            scores = model.predict([(query, c["row"]["embed_text"]) for c in candidates])
            for c, score in zip(candidates, scores):
                c["rerank_score"] = float(score)
            vals = [c["rerank_score"] for c in candidates]
            lo, hi = min(vals), max(vals)
            for c in candidates:
                if hi - lo < 1e-9:
                    c["rerank_norm"] = 1.0
                else:
                    c["rerank_norm"] = (c["rerank_score"] - lo) / (hi - lo)
                c["final_score"] = 0.45 * c["hybrid_score"] + 0.55 * c["rerank_norm"]
        except Exception as exc:
            _RUNTIME["reranker_status"] = "heuristic_fallback"
            _RUNTIME["reranker_error"] = str(exc)
            model = None
    if model is None:
        for c in candidates:
            overlap = _token_overlap(query, c["row"]["text"])
            title_bonus = _token_overlap(query, f"{c['row']['title']} {c['row']['section']}")
            c["rerank_score"] = 0.7 * overlap + 0.3 * title_bonus
            c["rerank_norm"] = c["rerank_score"]
            c["final_score"] = 0.65 * c["hybrid_score"] + 0.35 * c["rerank_norm"]
    candidates.sort(key=lambda x: x["final_score"], reverse=True)
    return candidates


def _apply_file_diversity(candidates: list[dict[str, Any]], k: int) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    file_counts: dict[str, int] = {}
    for item in candidates:
        path = str(item["row"]["path"])
        if file_counts.get(path, 0) >= 2 and len(selected) < k:
            continue
        selected.append(item)
        file_counts[path] = file_counts.get(path, 0) + 1
        if len(selected) >= k:
            break
    if len(selected) < k:
        seen = {x["row"]["chunk_id"] for x in selected}
        for item in candidates:
            if item["row"]["chunk_id"] in seen:
                continue
            selected.append(item)
            if len(selected) >= k:
                break
    return selected[:k]


def _split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def _compress_context(query: str, rows: list[sqlite3.Row]) -> str:
    if not SETTINGS.compression_enabled:
        return ""
    sentences: list[tuple[float, str, str, str]] = []
    for row in rows:
        for sentence in _split_sentences(str(row["text"]))[:12]:
            score = 0.8 * _token_overlap(query, sentence) + 0.2 * _token_overlap(query, f"{row['title']} {row['section']}")
            if score > 0:
                sentences.append((score, sentence, str(row["path"]), str(row["section"])))
    if not sentences:
        return ""
    sentences.sort(key=lambda x: x[0], reverse=True)
    picked = sentences[: SETTINGS.compression_max_sentences]
    return "\n".join(f"- {sent} [{Path(path).name} · {section}]" for _, sent, path, section in picked)


def _retrieve(query: str, k: int, debug: bool = False) -> dict[str, Any]:
    query = (query or "").strip()
    if not query:
        return RetrieveResponseModel(
            ok=True,
            citations=[],
            context="",
            compressed_context="",
            full_context="",
            timing_ms=0,
            retrieval_mode="hybrid+rerank+compression",
            embed_model=SETTINGS.embed_model,
            vec_status=_RUNTIME["vec_status"],
            reranker_status=_RUNTIME["reranker_status"],
            result_count=0,
            query_used=query,
        ).model_dump(exclude_none=True)
    t0 = time.time()
    k = max(1, min(int(k), 8))

    lexical_raw = _lexical_search(query, SETTINGS.lexical_candidates)
    semantic_raw = _semantic_search(query, SETTINGS.semantic_candidates)
    merged = _merge_results(lexical_raw, semantic_raw)

    chunk_ids = [chunk_id for chunk_id, _, _, _ in merged[: max(k * 4, SETTINGS.rerank_top_n)]]
    row_map = _fetch_chunk_rows(chunk_ids)

    candidates: list[dict[str, Any]] = []
    for chunk_id, hybrid_score, lexical_score, semantic_score in merged[: SETTINGS.rerank_top_n]:
        row = row_map.get(chunk_id)
        if row is None:
            continue
        candidates.append({
            "row": row,
            "hybrid_score": hybrid_score,
            "lexical_score": lexical_score,
            "semantic_score": semantic_score,
            "final_score": hybrid_score,
            "rerank_score": None,
        })

    candidates = _rerank(query, candidates)
    candidates = [c for c in candidates if c["final_score"] >= SETTINGS.min_final_score]
    candidates = _apply_file_diversity(candidates, max(k * 2, SETTINGS.rerank_keep_k))

    if len(candidates) >= 2:
        if candidates[0]["final_score"] >= SETTINGS.dominance_threshold and (
            candidates[0]["final_score"] - candidates[1]["final_score"]
        ) >= SETTINGS.dominance_margin:
            candidates = [candidates[0]]

    selected = candidates[:k]
    rows = [c["row"] for c in selected]
    citations = []
    raw_parts = []
    for c in selected:
        row = c["row"]
        citations.append({
            "path": row["path"],
            "chunk_id": int(row["chunk_id"]),
            "chunk_index": int(row["chunk_index"]),
            "title": row["title"],
            "section": row["section"],
            "start_char": int(row["start_char"]),
            "end_char": int(row["end_char"]),
            "score": round(float(c["final_score"]), 4),
            "hybrid_score": round(float(c["hybrid_score"]), 4),
            "rerank_score": None if c["rerank_score"] is None else round(float(c["rerank_score"]), 4),
            "lexical_score": round(float(c["lexical_score"]), 4),
            "semantic_score": round(float(c["semantic_score"]), 4),
            "text": str(row["text"]),
            "snippet": str(row["text"])[:280],
        })
        raw_parts.append(
            f"SOURCE: {row['path']} | title {row['title']} | section {row['section']} | "
            f"chunk {row['chunk_index']} | chars {row['start_char']}-{row['end_char']}\n{row['text']}"
        )

    compressed_context = _compress_context(query, rows)
    context = "\n\n---\n\n".join(raw_parts)
    elapsed = int((time.time() - t0) * 1000)
    payload = RetrieveResponseModel(
        ok=True,
        citations=[CitationModel(**item) for item in citations],
        context=compressed_context if compressed_context else context,
        compressed_context=compressed_context,
        full_context=context,
        timing_ms=elapsed,
        retrieval_mode="hybrid+rerank+compression",
        weights={
            "lexical_weight": SETTINGS.lexical_weight,
            "semantic_weight": SETTINGS.semantic_weight,
        },
        lexical_candidates=SETTINGS.lexical_candidates,
        semantic_candidates=SETTINGS.semantic_candidates,
        rerank_enabled=SETTINGS.rerank_enabled,
        rerank_model=SETTINGS.rerank_model,
        embed_model=SETTINGS.embed_model,
        vec_status=_RUNTIME["vec_status"],
        reranker_status=_RUNTIME["reranker_status"],
        result_count=len(citations),
        query_used=query,
        debug_candidates=[CitationModel(**item) for item in citations] if debug else None,
    )
    return payload.model_dump(exclude_none=True)


def _schedule_next(expr: str, now: int | None = None) -> int:
    now = int(time.time()) if now is None else int(now)
    aliases = {"@hourly": 3600, "@daily": 86400, "@weekly": 604800}
    if expr in aliases:
        return now + aliases[expr]
    parts = expr.split()
    if len(parts) == 5 and parts[0].startswith("*/") and parts[0][2:].isdigit():
        return now + int(parts[0][2:]) * 60
    return now + 3600


def _scheduler_loop() -> None:
    while not SCHED_STOP.is_set():
        try:
            con = _db()
            try:
                rows = con.execute("SELECT * FROM jobs WHERE enabled = 1 ORDER BY id").fetchall()
            finally:
                con.close()
            now = int(time.time())
            for row in rows:
                next_run_ts = row["next_run_ts"] or _schedule_next(row["schedule"], now)
                if row["next_run_ts"] is None:
                    con = _db()
                    try:
                        con.execute("UPDATE jobs SET next_run_ts=?, updated_at=? WHERE id=?", (next_run_ts, now, row["id"]))
                        con.commit()
                    finally:
                        con.close()
                if next_run_ts <= now:
                    _reindex(max_files=row["max_files_per_run"])
                    con = _db()
                    try:
                        con.execute(
                            "UPDATE jobs SET last_run_ts=?, next_run_ts=?, updated_at=? WHERE id=?",
                            (now, _schedule_next(row["schedule"], now), now, row["id"]),
                        )
                        con.commit()
                    finally:
                        con.close()
        except Exception as exc:
            log.warning("scheduler loop error: %s", exc)
        SCHED_STOP.wait(15)


def startup() -> None:
    global SCHED_THREAD
    _ensure_state()
    _init_db()
    _load_config()
    _save_config()
    _maybe_load_reranker()
    if SCHED_THREAD is None or not SCHED_THREAD.is_alive():
        SCHED_STOP.clear()
        SCHED_THREAD = threading.Thread(target=_scheduler_loop, daemon=True, name="indexer-scheduler")
        SCHED_THREAD.start()


def shutdown() -> None:
    SCHED_STOP.set()


@asynccontextmanager
async def lifespan(app: FastAPI):
    startup()
    try:
        yield
    finally:
        shutdown()


app = FastAPI(title="Aster Indexer", version="2.0.0", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, Any]:
    provider_error = None
    try:
        _load_sqlite_vec()
    except Exception as exc:
        provider_error = str(exc)
    return {
        "ok": True,
        "service": APP_NAME,
        "state_dir": str(STATE_DIR),
        "db_path": str(DB_PATH),
        "scheduler_alive": bool(SCHED_THREAD and SCHED_THREAD.is_alive()),
        "allowed_paths_count": len(_allowed_paths()),
        "last_run_ts": LAST_ACTIVITY.get("last_run_ts"),
        "last_run_result": LAST_ACTIVITY.get("last_run_result"),
        "embed_model": SETTINGS.embed_model,
        "vec_status": _RUNTIME["vec_status"],
        "vec_error": _RUNTIME["vec_error"] or provider_error,
        "embed_dim": _RUNTIME["embed_dim"],
        "reranker_status": _RUNTIME["reranker_status"],
        "reranker_error": _RUNTIME["reranker_error"],
    }


@app.get("/status")
def status() -> dict[str, Any]:
    con = _db()
    try:
        indexed_files = int(con.execute("SELECT COUNT(*) FROM files").fetchone()[0])
        indexed_chunks = int(con.execute("SELECT COUNT(*) FROM chunks").fetchone()[0])
        embedded_chunks = int(con.execute("SELECT COUNT(*) FROM chunk_embeddings").fetchone()[0])
        jobs = [dict(r) for r in con.execute("SELECT * FROM jobs ORDER BY id").fetchall()]
    finally:
        con.close()
    return {
        "ok": True,
        "indexed_files": indexed_files,
        "indexed_chunks": indexed_chunks,
        "embedded_chunks": embedded_chunks,
        "allowed_paths": _allowed_paths(),
        "jobs": jobs,
        "config": asdict(SETTINGS),
        "runtime": _RUNTIME,
    }


@app.get("/paths")
def list_paths() -> dict[str, Any]:
    return {"ok": True, "allowed_paths": _allowed_paths()}


@app.post("/paths")
def add_path(req: PathAddRequest) -> dict[str, Any]:
    return _add_path(req.path)


@app.post("/reindex")
def reindex(req: JobRunRequest | None = None) -> dict[str, Any]:
    return _reindex(max_files=(req.max_files_per_run if req else None))


@app.post("/retrieve", response_model=RetrieveResponseModel)
def retrieve(req: RetrieveRequest) -> dict[str, Any]:
    return _retrieve(req.query, req.k, req.debug)


@app.get("/documents")
def list_documents(limit: int = 50) -> dict[str, Any]:
    return _list_documents(limit=limit)


@app.get("/config")
def get_config() -> dict[str, Any]:
    return {"ok": True, "config": asdict(SETTINGS)}


@app.post("/config")
def update_config(req: ConfigUpdate) -> dict[str, Any]:
    data = req.model_dump(exclude_none=True)
    for key, value in data.items():
        setattr(SETTINGS, key, value)
    _save_config()
    return {"ok": True, "config": asdict(SETTINGS)}


@app.get("/jobs")
def list_jobs() -> dict[str, Any]:
    con = _db()
    try:
        jobs = [dict(r) for r in con.execute("SELECT * FROM jobs ORDER BY id").fetchall()]
        return {"ok": True, "jobs": jobs}
    finally:
        con.close()


@app.post("/jobs")
def create_job(req: SchedulerJobCreate) -> dict[str, Any]:
    now = int(time.time())
    con = _db()
    try:
        cur = con.execute(
            """
            INSERT INTO jobs(name, schedule, enabled, max_files_per_run, last_run_ts, next_run_ts, created_at, updated_at)
            VALUES (?, ?, ?, ?, NULL, ?, ?, ?)
            """,
            (
                req.name,
                req.schedule,
                1 if req.enabled else 0,
                req.max_files_per_run,
                _schedule_next(req.schedule, now),
                now,
                now,
            ),
        )
        con.commit()
        return {"ok": True, "job_id": int(cur.lastrowid)}
    finally:
        con.close()


@app.patch("/jobs/{job_id}")
def update_job(job_id: int, req: SchedulerJobUpdate) -> dict[str, Any]:
    data = req.model_dump(exclude_none=True)
    if not data:
        return {"ok": True, "job_id": job_id, "updated": False}
    fields = []
    values = []
    for key, value in data.items():
        if key == "enabled":
            value = 1 if value else 0
        fields.append(f"{key}=?")
        values.append(value)
    fields.append("updated_at=?")
    values.append(int(time.time()))
    values.append(job_id)
    con = _db()
    try:
        cur = con.execute(f"UPDATE jobs SET {', '.join(fields)} WHERE id=?", values)
        con.commit()
        return {"ok": True, "job_id": job_id, "updated": cur.rowcount > 0}
    finally:
        con.close()
