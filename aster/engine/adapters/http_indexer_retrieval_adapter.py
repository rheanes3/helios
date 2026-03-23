from __future__ import annotations

from typing import Any

import requests

from aster.engine.adapters.base_retrieval_adapter import BaseRetrievalAdapter
from aster.engine.models.retrieval_io import RetrievalChunk, RetrievalRequest, RetrievalResponse
from aster.settings import DEFAULT_INDEXER_URL


class HttpIndexerRetrievalAdapter(BaseRetrievalAdapter):
    """HTTP adapter that isolates the system agent from the indexer API contract."""

    def __init__(self, default_indexer_url: str = DEFAULT_INDEXER_URL, timeout_seconds: int = 90) -> None:
        self.default_indexer_url = default_indexer_url
        self.timeout_seconds = timeout_seconds

    def _build_url(self, request: RetrievalRequest) -> str:
        indexer_url = request.metadata.get('indexer_url') or self.default_indexer_url
        return indexer_url.rstrip('/') + '/retrieve'

    def _citation_to_chunk(self, item: dict[str, Any]) -> RetrievalChunk:
        content = (
            str(item.get('quote') or item.get('snippet') or item.get('text') or '').strip()
            or f"{item.get('title') or ''} {item.get('section') or ''}".strip()
            or str(item.get('path') or '')
        )
        return RetrievalChunk(
            content=content,
            source=item.get('path'),
            score=item.get('score'),
            metadata=item,
        )

    def retrieve(self, request: RetrievalRequest) -> RetrievalResponse:
        try:
            response = requests.post(
                self._build_url(request),
                json={'query': request.query_text, 'k': request.max_chunks, 'debug': bool(request.metadata.get('debug', False))},
                timeout=self.timeout_seconds,
            )
            response.raise_for_status()
            data = response.json() if response.content else {}
        except Exception as exc:
            return RetrievalResponse(ok=False, retrieval_text='', chunks=[], metadata={'adapter': 'http-indexer', 'error': str(exc)})

        citations = data.get('citations') or []
        chunks = [self._citation_to_chunk(item) for item in citations[: request.max_chunks] if isinstance(item, dict)]
        retrieval_text = (data.get('compressed_context') or data.get('context') or '').strip()
        return RetrievalResponse(
            ok=bool(data.get('ok', True)),
            retrieval_text=retrieval_text,
            chunks=chunks,
            metadata={
                'adapter': 'http-indexer',
                'indexer_ok': bool(data.get('ok', True)),
                'retrieval_mode': data.get('retrieval_mode'),
                'timing_ms': data.get('timing_ms', 0),
                'citations': citations,
                'raw': data,
            },
        )
