from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Iterator

import requests


@dataclass(slots=True)
class ServiceState:
    agent_ready: bool = False
    indexer_ready: bool = False
    agent_error: str | None = None
    indexer_error: str | None = None
    allowed_paths: list[str] = field(default_factory=list)
    agent_health: dict[str, Any] = field(default_factory=dict)
    indexer_health: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class StreamEvent:
    event: str
    data: dict[str, Any]


@dataclass(slots=True)
class ChatStreamHandle:
    response: requests.Response

    def close(self) -> None:
        self.response.close()

    def iter_events(self) -> Iterator[StreamEvent]:
        current_event: str | None = None
        for raw in self.response.iter_lines(decode_unicode=True, chunk_size=1):
            if raw is None:
                continue
            line = raw.strip()
            if not line:
                continue
            if line.startswith('event:'):
                current_event = line.split(':', 1)[1].strip()
                continue
            if not line.startswith('data:'):
                continue
            body = line.split(':', 1)[1].strip()
            data: dict[str, Any]
            try:
                loaded = json.loads(body)
                data = loaded if isinstance(loaded, dict) else {'value': loaded}
            except Exception:
                data = {'raw': body}
            yield StreamEvent(event=current_event or 'message', data=data)


class HeliosClient:
    """Transport client reusable by GTK, CLI, and other frontends."""

    def __init__(self, agent_url: str, indexer_url: str) -> None:
        self.agent_url = agent_url.rstrip('/')
        self.indexer_url = indexer_url.rstrip('/')

    def configure(self, *, agent_url: str | None = None, indexer_url: str | None = None) -> None:
        if agent_url:
            self.agent_url = agent_url.rstrip('/')
        if indexer_url:
            self.indexer_url = indexer_url.rstrip('/')

    def fetch_service_state(self, timeout: int = 5) -> ServiceState:
        state = ServiceState()
        try:
            r = requests.get(self.agent_url + '/health', timeout=timeout)
            r.raise_for_status()
            state.agent_health = r.json()
            state.agent_ready = True
        except Exception as exc:
            state.agent_error = f'brain error: {exc}'

        try:
            r = requests.get(self.indexer_url + '/health', timeout=timeout)
            r.raise_for_status()
            state.indexer_health = r.json()
            state.indexer_ready = True
            paths_resp = requests.get(self.indexer_url + '/paths', timeout=timeout)
            paths_resp.raise_for_status()
            state.allowed_paths = paths_resp.json().get('allowed_paths', []) or []
        except Exception as exc:
            state.indexer_error = f'librarian error: {exc}'
        return state

    def connect_assistant(
        self,
        *,
        session_id: str,
        assistant_name: str = 'Aster',
        client_version: str = 'HeliosGTK-1.0.0',
        timeout: int = 30,
    ) -> dict[str, Any]:
        payload = {
            'session_id': session_id,
            'assistant_name': assistant_name,
            'indexer_url': self.indexer_url,
            'client_version': client_version,
        }
        r = requests.post(self.agent_url + '/assistant/connect', json=payload, timeout=timeout)
        r.raise_for_status()
        return r.json()

    def flush_session(self, session_id: str, timeout: int = 3) -> None:
        requests.post(self.agent_url + '/state/flush', json={'session_id': session_id}, timeout=timeout)

    def allow_path(self, path: str, timeout: int = 15) -> dict[str, Any]:
        r = requests.post(self.indexer_url + '/paths', json={'path': path}, timeout=timeout)
        r.raise_for_status()
        return r.json()

    def create_schedule(self, payload: dict[str, Any], timeout: int = 15) -> dict[str, Any]:
        r = requests.post(self.indexer_url + '/jobs', json=payload, timeout=timeout)
        r.raise_for_status()
        return r.json()

    def open_chat_stream(
        self,
        payload: dict[str, Any],
        *,
        timeout: int = 300,
    ) -> ChatStreamHandle:
        resp = requests.post(
            self.agent_url + '/chat_stream',
            json=payload,
            stream=True,
            timeout=timeout,
            headers={'Accept': 'text/event-stream'},
        )
        resp.raise_for_status()
        return ChatStreamHandle(response=resp)
