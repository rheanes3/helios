from __future__ import annotations

from collections.abc import Iterable

from aster.engine.models.session import Session


class SessionRegistry:
    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}

    def get(self, session_id: str) -> Session | None:
        return self._sessions.get(session_id)

    def put(self, session: Session) -> Session:
        self._sessions[session.session_id] = session
        return session

    def delete(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)

    def list_active(self) -> list[Session]:
        return list(self._sessions.values())

    def values(self) -> Iterable[Session]:
        return self._sessions.values()
