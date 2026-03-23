from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class RetrievalRequest:
    session_id: str
    query_text: str
    participant_id: str | None = None
    identity_id: str | None = None
    use_rag: bool = True
    max_chunks: int = 5
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class RetrievalChunk:
    content: str
    source: str | None = None
    score: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class RetrievalResponse:
    ok: bool
    retrieval_text: str = ''
    chunks: list[RetrievalChunk] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
