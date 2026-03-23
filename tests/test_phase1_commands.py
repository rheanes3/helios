from fastapi.testclient import TestClient

from app import app


def test_connect_returns_phase1_fields():
    client = TestClient(app)
    r = client.post('/assistant/connect', json={'session_id': 'qa-room'})
    assert r.status_code == 200
    data = r.json()
    assert data['ok'] is True
    assert data['session_id'] == 'qa-room'
    assert data['role'] == 'user'
    assert data['assistant_role'] == 'host'
    assert data['participant_id']


def test_chat_stream_session_command_sends_expected_events():
    client = TestClient(app)
    client.post('/assistant/connect', json={'session_id': 'cmd-room'})
    r = client.post('/chat_stream', json={'session_id': 'cmd-room', 'message': '/session'})
    assert r.status_code == 200
    text = r.text
    assert 'event: routing' in text
    assert 'event: start' in text
    assert 'event: delta' in text
    assert 'event: citations' in text
    assert 'event: done' in text
    assert 'Session: cmd-room' in text


def test_join_command_switches_rooms():
    client = TestClient(app)
    client.post('/assistant/connect', json={'session_id': 'room-a'})
    r = client.post('/chat_stream', json={'session_id': 'room-a', 'message': '/join room-b'})
    assert r.status_code == 200
    assert "Joined session 'room-b'." in r.text
