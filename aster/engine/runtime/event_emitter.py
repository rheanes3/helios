from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any


class EventEmitter:
    def event(self, name: str, payload: dict[str, Any]) -> str:
        return f"event: {name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

    def message(self, text: str) -> str:
        return self.event('message', {'text': text})

    def error(self, text: str) -> str:
        return self.event('error', {'error': text})

    def done(self, payload: dict[str, Any] | None = None) -> str:
        return self.event('done', payload or {'ok': True})

    def chunk_stream(self, text: str, chunk_size: int = 120) -> Iterator[str]:
        for i in range(0, len(text), chunk_size):
            yield self.event('token', {'text': text[i:i + chunk_size]})
