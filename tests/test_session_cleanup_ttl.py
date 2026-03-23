from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from aster.app_factory import create_app


def test_prune_sessions_removes_idle_sessions_past_ttl() -> None:
    app = create_app()
    runtime = app.state.runtime
    runtime.session_idle_ttl_sec = 60

    stale = runtime.get_or_create_session('stale-session')
    runtime.get_or_create_human(stale.session_id)
    runtime.get_or_create_ai(stale.session_id)
    fresh = runtime.get_or_create_session('fresh-session')
    runtime.get_or_create_human(fresh.session_id)
    runtime.get_or_create_ai(fresh.session_id)
    fresh.updated_at = datetime.now(UTC) - timedelta(seconds=10)
    stale.updated_at = datetime.now(UTC) - timedelta(seconds=120)

    result = runtime.prune_sessions(now=datetime.now(UTC))

    assert result['expired_removed'] == 1
    assert runtime.session_service.get_session('stale-session') is None
    assert runtime.session_service.get_session('fresh-session') is not None
    remaining_participants = list(runtime.participant_registry.values())
    assert len(remaining_participants) == 2
    assert all(p.session_id == 'fresh-session' for p in remaining_participants)


def test_get_or_create_session_prunes_expired_sessions_before_creating_new_one() -> None:
    app = create_app()
    runtime = app.state.runtime
    runtime.session_idle_ttl_sec = 30

    stale = runtime.get_or_create_session('old-room')
    runtime.get_or_create_human(stale.session_id)
    runtime.get_or_create_ai(stale.session_id)
    stale.updated_at = datetime.now(UTC) - timedelta(seconds=31)

    created = runtime.get_or_create_session('new-room')

    assert created.session_id == 'new-room'
    assert runtime.session_service.get_session('old-room') is None
    assert runtime.session_service.get_session('new-room') is not None


def test_cleanup_loop_is_started_in_app_lifespan() -> None:
    app = create_app()
    with TestClient(app) as client:
        response = client.get('/health')
        assert response.status_code == 200
        assert client.app.state.session_cleanup_task is not None
        assert not client.app.state.session_cleanup_task.done()
