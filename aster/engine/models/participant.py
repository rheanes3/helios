from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any


def utc_now() -> datetime:
    return datetime.now(UTC)


class ParticipantType(str, Enum):
    HUMAN = 'human'
    AI = 'ai'


class SessionRole(str, Enum):
    USER = 'user'
    MODERATOR = 'moderator'
    HOST = 'host'


@dataclass(slots=True)
class AIPrivateMemory:
    summary: str = ''
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class Participant:
    participant_id: str
    identity_id: str
    participant_type: ParticipantType
    session_id: str
    role: SessionRole
    connected: bool = True
    joined_at: datetime = field(default_factory=utc_now)
    last_active_at: datetime = field(default_factory=utc_now)
    ai_private_memory: AIPrivateMemory | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def touch(self) -> None:
        self.last_active_at = utc_now()
