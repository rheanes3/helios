from __future__ import annotations

from fastapi.testclient import TestClient

from app import app
from aster.runtime_service import _extract_model_text


class _FakeResponse:
    def __init__(self, payload: dict):
        self._payload = payload
        self.content = b'{}'

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._payload


def test_extract_model_text_supports_ollama_response_field():
    payload = {'response': 'Hello from response field.'}
    assert _extract_model_text(payload) == 'Hello from response field.'


def test_extract_model_text_supports_structured_content_list():
    payload = {
        'message': {
            'content': [
                {'type': 'text', 'text': 'Hello'},
                {'type': 'output_text', 'text': 'world'},
            ]
        }
    }
    assert _extract_model_text(payload) == 'Hello\nworld'


def test_chat_stream_emits_delta_when_provider_uses_response_field(monkeypatch):
    def fake_post(*args, **kwargs):
        return _FakeResponse({'response': 'Recovered non-empty answer.'})

    monkeypatch.setattr('aster.runtime_service.requests.post', fake_post)

    client = TestClient(app)
    client.post('/assistant/connect', json={'session_id': 'empty-response-fix'})
    r = client.post(
        '/chat_stream',
        json={'session_id': 'empty-response-fix', 'message': 'hello there', 'use_rag': False},
    )

    assert r.status_code == 200
    assert 'event: delta' in r.text
    assert 'Recovered non-empty answer.' in r.text
    assert 'Model returned no content.' not in r.text
