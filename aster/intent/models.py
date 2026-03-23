from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class IntentType(str, Enum):
    GENERAL = 'general'
    DOCUMENT = 'document'
    DOCUMENT_LIST = 'document_list'
    SYSTEM = 'system'
    CHAT = 'chat'
    COMMAND = 'command'
    EMPTY = 'empty'
    UNKNOWN = 'unknown'


@dataclass(slots=True)
class IntentSignal:
    name: str
    matched_text: str
    weight: float
    reason: str


@dataclass(slots=True)
class IntentResult:
    primary_intent: IntentType
    confidence: float
    signals: list[IntentSignal] = field(default_factory=list)
    use_rag: bool = False
    use_tools: bool = False
    require_grounding: bool = False
    allow_general_fallback: bool = True
    reasons: list[str] = field(default_factory=list)
    retrieval_mode: str | None = None
