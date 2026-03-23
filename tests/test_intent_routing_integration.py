from __future__ import annotations

from types import SimpleNamespace

from aster.chat_stream_runtime import stream_chat
from aster.models import ChatRequest
from app import app


class _FakeAIResult(SimpleNamespace):
    ok: bool
    response_text: str


def test_general_question_does_not_call_retrieval(monkeypatch):
    runtime = app.state.runtime
    retrieval_called = {'value': False}

    def fake_retrieve(**kwargs):
        retrieval_called['value'] = True
        raise AssertionError('general question should not call retrieval')

    def fake_generate_for_session(**kwargs):
        assert kwargs['intent'] == 'general'
        assert kwargs['retrieval_text'] == ''
        return _FakeAIResult(ok=True, response_text='General answer')

    monkeypatch.setattr(runtime.retrieval_service, 'retrieve', fake_retrieve)
    monkeypatch.setattr(runtime.ai_runtime_service, 'generate_for_session', fake_generate_for_session)

    chunks = list(stream_chat(ChatRequest(session_id='intent-general', message='How does nuclear fission work?', use_rag=True), runtime))
    text = ''.join(chunks)

    assert retrieval_called['value'] is False
    assert 'General answer' in text
    assert 'event: error' not in text


def test_document_question_without_support_returns_grounded_fallback(monkeypatch):
    runtime = app.state.runtime

    def fake_retrieve(**kwargs):
        return SimpleNamespace(ok=True, retrieval_text='', metadata={'citations': [], 'retrieval_mode': 'hybrid'})

    def fake_generate_for_session(**kwargs):
        raise AssertionError('document question without support should not call model generation')

    monkeypatch.setattr(runtime.retrieval_service, 'retrieve', fake_retrieve)
    monkeypatch.setattr(runtime.ai_runtime_service, 'generate_for_session', fake_generate_for_session)

    chunks = list(stream_chat(ChatRequest(session_id='intent-doc', message='What do my documents say about architecture?', use_rag=True, debug_rag=True), runtime))
    text = ''.join(chunks)

    assert 'I could not find grounded support for that in your indexed documents.' in text
    assert 'finish_reason' in text and 'grounded_no_support' in text
