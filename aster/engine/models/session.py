from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any

from aster.engine.models.transcript import TranscriptEntry


def utc_now() -> datetime:
    return datetime.now(UTC)


class SessionState(str, Enum):
    ACTIVE = 'active'
    CLOSING = 'closing'
    CLOSED = 'closed'


@dataclass(slots=True)
class SessionWorkingMemory:
    summary: str = ''
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class Session:
    session_id: str
    state: SessionState = SessionState.ACTIVE
    assistant_name: str = 'Aster'
    indexer_url: str = 'http://127.0.0.1:8713'
    participant_ids: list[str] = field(default_factory=list)
    policy_refs: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    required_roles: dict[str, int | str] = field(default_factory=lambda: {'user': 1})
    role_occupancy: dict[str, int] = field(default_factory=lambda: {'host': 0, 'moderator': 0, 'user': 0})
    transcript: list[TranscriptEntry] = field(default_factory=list)
    working_memory: SessionWorkingMemory = field(default_factory=SessionWorkingMemory)
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)
    close_reason: str | None = None

    def touch(self) -> None:
        self.updated_at = utc_now()
