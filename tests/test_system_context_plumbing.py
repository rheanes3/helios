from __future__ import annotations

from types import SimpleNamespace

from aster.chat_stream_runtime import stream_chat
from aster.models import ChatRequest
from app import app


class _FakeAIResult(SimpleNamespace):
    ok: bool
    response_text: str


def test_system_context_routes_as_system_help_and_reaches_model(monkeypatch):
    runtime = app.state.runtime
    seen: dict[str, object] = {}

    def fake_generate_for_session(**kwargs):
        seen.update(kwargs)
        return _FakeAIResult(ok=True, response_text='System-aware answer')

    monkeypatch.setattr(runtime.ai_runtime_service, 'generate_for_session', fake_generate_for_session)

    chunks = list(
        stream_chat(
            ChatRequest(
                session_id='system-context-direct',
                message='How much memory am I using?',
                use_rag=False,
                system_context={'memory': {'used_gb': 12, 'total_gb': 32}},
            ),
            runtime,
        )
    )
    text = ''.join(chunks)

    assert 'System-aware answer' in text
    assert seen['intent'] == 'system_help'
    assert seen['system_context'] == {'memory': {'used_gb': 12, 'total_gb': 32}}


def test_system_context_metadata_fallback_is_supported(monkeypatch):
    runtime = app.state.runtime
    seen: dict[str, object] = {}

    def fake_generate_for_session(**kwargs):
        seen.update(kwargs)
        return _FakeAIResult(ok=True, response_text='Metadata fallback answer')

    monkeypatch.setattr(runtime.ai_runtime_service, 'generate_for_session', fake_generate_for_session)

    chunks = list(
        stream_chat(
            ChatRequest(
                session_id='system-context-metadata',
                message='What CPU do I have?',
                use_rag=False,
                metadata={'system_context': {'cpu': {'model': 'Ryzen'}}},
            ),
            runtime,
        )
    )
    text = ''.join(chunks)

    assert 'Metadata fallback answer' in text
    assert seen['intent'] == 'system_help'
    assert seen['system_context'] == {'cpu': {'model': 'Ryzen'}}


def test_build_model_request_includes_system_context_block():
    runtime = app.state.runtime
    session = runtime.get_or_create_session('system-context-prompt')
    human = runtime.get_or_create_human(session.session_id)
    ai = runtime.get_or_create_ai(session.session_id)

    request, debug = runtime.ai_runtime_service.build_model_request(
        human_actor=human,
        ai_actor=ai,
        latest_user_message='How is this machine doing?',
        retrieval_text='',
        system_context={'cpu': {'load_avg_1m': 0.42}, 'memory': {'used_gb': 8}},
        intent='system_help',
    )

    assert 'SYSTEM CONTEXT (USER-SUPPLIED FOR THIS TURN ONLY)' in request.system_text
    assert 'load_avg_1m' in request.system_text
    assert request.metadata['system_context_present'] is True
    assert 'user-supplied system context above' in request.user_text
    assert debug['prompt']['system_text'] == request.system_text
