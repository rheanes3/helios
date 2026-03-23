from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any
from uuid import uuid4


def utc_now() -> datetime:
    return datetime.now(UTC)


def new_entry_id() -> str:
    return str(uuid4())


class TranscriptEntryType(str, Enum):
    HUMAN = 'human'
    AI = 'ai'
    SYSTEM_EVENT = 'system_event'
    TOOL = 'tool'


@dataclass(slots=True)
class TranscriptEntry:
    entry_id: str = field(default_factory=new_entry_id)
    session_id: str = ''
    participant_id: str | None = None
    entry_type: TranscriptEntryType = TranscriptEntryType.SYSTEM_EVENT
    timestamp: datetime = field(default_factory=utc_now)
    content: str = ''
    metadata: dict[str, Any] = field(default_factory=dict)
