from __future__ import annotations

import time
from types import SimpleNamespace

from aster.chat_stream_runtime import stream_chat
from aster.models import ChatRequest
from app import app


class _FakeAIResult(SimpleNamespace):
    ok: bool
    response_text: str


def test_stream_chat_emits_ordered_lifecycle_events(monkeypatch):
    runtime = app.state.runtime

    def fake_generate_for_session(**kwargs):
        return _FakeAIResult(ok=True, response_text='hello world')

    monkeypatch.setattr(runtime.ai_runtime_service, 'generate_for_session', fake_generate_for_session)

    events = list(stream_chat(ChatRequest(session_id='lifecycle-ordered', message='hello', use_rag=False), runtime))
    text = ''.join(events)

    assert text.count('event: start') == 1
    assert text.count('event: done') == 1
    assert text.index('event: routing') < text.index('event: start') < text.index('event: delta') < text.index('event: citations') < text.index('event: done')


def test_stream_chat_sends_keepalive_while_waiting(monkeypatch):
    runtime = app.state.runtime

    def fake_generate_for_session(**kwargs):
        time.sleep(10.2)
        return _FakeAIResult(ok=True, response_text='slow answer')

    monkeypatch.setattr(runtime.ai_runtime_service, 'generate_for_session', fake_generate_for_session)

    chunks = list(stream_chat(ChatRequest(session_id='lifecycle-keepalive', message='hello', use_rag=False), runtime))
    text = ''.join(chunks)

    assert 'event: start' in text
    assert ': keep-alive' in text
    assert 'event: delta' in text
    assert 'slow answer' in text
    assert text.count('event: done') == 1


def test_stream_chat_emits_error_then_done_when_generation_fails(monkeypatch):
    runtime = app.state.runtime

    def fake_generate_for_session(**kwargs):
        raise RuntimeError('boom')

    monkeypatch.setattr(runtime.ai_runtime_service, 'generate_for_session', fake_generate_for_session)

    chunks = list(stream_chat(ChatRequest(session_id='lifecycle-error', message='hello', use_rag=False), runtime))
    text = ''.join(chunks)

    assert 'event: start' in text
    assert 'event: error' in text
    assert 'boom' in text
    assert text.count('event: done') == 1
    assert text.index('event: error') < text.index('event: done')
