from __future__ import annotations

from fastapi.testclient import TestClient

from aster.app_factory import create_app
from aster.engine.models.transcript import TranscriptEntryType


def test_connect_bootstrap_emits_single_greeting_and_persists_to_transcript():
    app = create_app()
    client = TestClient(app)
    runtime = app.state.runtime

    first = client.post('/assistant/connect', json={'session_id': 'bootstrap-room'})
    assert first.status_code == 200
    payload = first.json()
    assert payload['greeting_emitted'] is True
    assert payload['assistant_role'] == 'host'
    assert payload['role'] == 'user'
    assert len(payload['initial_messages']) == 1
    assert "Hi, I'm" in payload['initial_messages'][0]['content']

    session = runtime.session_service.get_session('bootstrap-room')
    assert session is not None
    ai_entries = [e for e in session.transcript if e.entry_type == TranscriptEntryType.AI]
    assert len(ai_entries) == 1
    assert ai_entries[0].metadata['bootstrap_kind'] == 'greeting'

    second = client.post('/assistant/connect', json={'session_id': 'bootstrap-room'})
    assert second.status_code == 200
    payload2 = second.json()
    assert payload2['greeting_emitted'] is False
    assert payload2['initial_messages'] == []

    session = runtime.session_service.get_session('bootstrap-room')
    ai_entries = [e for e in session.transcript if e.entry_type == TranscriptEntryType.AI]
    assert len(ai_entries) == 1


def test_bootstrap_does_not_duplicate_after_user_message_and_resume():
    app = create_app()
    runtime = app.state.runtime
    bootstrap = runtime.bootstrap_session('resume-room')
    session = bootstrap['session']
    human = bootstrap['human']

    runtime.transcript_service.append_human_message(session, human.participant_id, 'hello again')

    resumed = runtime.bootstrap_session('resume-room')
    assert resumed['initial_messages'] == []

    ai_entries = [e for e in session.transcript if e.entry_type == TranscriptEntryType.AI]
    assert len(ai_entries) == 1


def test_bootstrap_creates_one_human_and_one_ai_participant_for_v1():
    app = create_app()
    runtime = app.state.runtime

    runtime.bootstrap_session('participants-room')
    runtime.bootstrap_session('participants-room')

    participants = runtime.participant_service.list_session_participants('participants-room')
    assert len(participants) == 2
    kinds = sorted((p.participant_type.value, p.role.value) for p in participants)
    assert kinds == [('ai', 'host'), ('human', 'user')]
