from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class SystemEventType(str, Enum):
    SESSION_CREATED = 'session_created'
    PARTICIPANT_JOINED = 'participant_joined'
    PARTICIPANT_LEFT = 'participant_left'
    ROLE_CHANGED = 'role_changed'
    ROLE_MISSING = 'role_missing'
    SESSION_CLOSING = 'session_closing'
    SESSION_CLOSED = 'session_closed'
    COMMAND = 'command'
    TOOL = 'tool'


@dataclass(slots=True)
class SystemEvent:
    event_type: SystemEventType
    message: str
    metadata: dict[str, Any] = field(default_factory=dict)
