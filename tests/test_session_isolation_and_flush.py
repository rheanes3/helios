from __future__ import annotations

from fastapi.testclient import TestClient

from aster.app_factory import create_app



def test_session_isolation_keeps_transcript_context_separate():
    app = create_app()
    runtime = app.state.runtime

    alpha = runtime.get_or_create_session('alpha-room')
    alpha_human = runtime.get_or_create_human(alpha.session_id, identity_id='alpha-human')
    alpha_ai = runtime.get_or_create_ai(alpha.session_id)
    runtime.transcript_service.append_human_message(
        session=alpha,
        participant_id=alpha_human.participant_id,
        content='Alpha secret: only alpha should contain this sentence.',
    )
    runtime.transcript_service.append_ai_message(
        session=alpha,
        participant_id=alpha_ai.participant_id,
        content='Alpha acknowledgement.',
    )

    beta = runtime.get_or_create_session('beta-room')
    beta_human = runtime.get_or_create_human(beta.session_id, identity_id='beta-human')
    beta_ai = runtime.get_or_create_ai(beta.session_id)
    runtime.transcript_service.append_human_message(
        session=beta,
        participant_id=beta_human.participant_id,
        content='Beta note: this message belongs only to beta.',
    )

    request, debug = runtime.ai_runtime_service.build_model_request(
        human_actor=beta_human,
        ai_actor=beta_ai,
        latest_user_message='Summarize my recent context.',
        retrieval_text='',
        intent='general',
    )

    prompt_text = debug['prompt']['system_text'] + '\n\n' + request.user_text

    assert 'Beta note: this message belongs only to beta.' in prompt_text
    assert 'Alpha secret: only alpha should contain this sentence.' not in prompt_text
    assert runtime.session_service.get_session('alpha-room') is not None
    assert runtime.session_service.get_session('beta-room') is not None



def test_state_flush_removes_only_target_session_and_its_participants():
    app = create_app()
    client = TestClient(app)
    runtime = app.state.runtime

    alpha = client.post('/assistant/connect', json={'session_id': 'flush-alpha'})
    beta = client.post('/assistant/connect', json={'session_id': 'flush-beta'})
    assert alpha.status_code == 200
    assert beta.status_code == 200
    alpha_participant_id = alpha.json()['participant_id']

    # Each connected session also gets a default AI participant.
    assert runtime.session_service.get_session('flush-alpha') is not None
    assert runtime.session_service.get_session('flush-beta') is not None
    assert len(list(runtime.participant_registry.values())) == 4

    flush = client.post('/state/flush', json={'session_id': 'flush-alpha'})
    assert flush.status_code == 200
    assert flush.json() == {'ok': True, 'session_id': 'flush-alpha', 'removed': True}

    assert runtime.session_service.get_session('flush-alpha') is None
    assert runtime.session_service.get_session('flush-beta') is not None
    remaining_participants = list(runtime.participant_registry.values())
    assert len(remaining_participants) == 2
    assert all(p.session_id == 'flush-beta' for p in remaining_participants)
    assert runtime.participant_registry.get(alpha_participant_id) is None



def test_state_flush_without_session_id_clears_all_sessions_and_participants():
    app = create_app()
    client = TestClient(app)
    runtime = app.state.runtime

    assert client.post('/assistant/connect', json={'session_id': 'flush-all-a'}).status_code == 200
    assert client.post('/assistant/connect', json={'session_id': 'flush-all-b'}).status_code == 200
    assert len(runtime.session_registry.list_active()) == 2
    assert len(list(runtime.participant_registry.values())) == 4

    flush = client.post('/state/flush', json={})
    assert flush.status_code == 200
    assert flush.json() == {'ok': True, 'session_count': 0}
    assert runtime.session_registry.list_active() == []
    assert list(runtime.participant_registry.values()) == []
