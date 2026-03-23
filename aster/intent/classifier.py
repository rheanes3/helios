from __future__ import annotations

from .models import IntentResult, IntentSignal, IntentType
from .normalize import normalize_message
from .rules import (
    CHAT_CUES,
    DOCUMENT_LIST_CUES,
    DOCUMENT_OWNERSHIP_CUES,
    DOCUMENT_QUERY_CUES,
    GENERAL_KNOWLEDGE_CUES,
    SYSTEM_CUES,
)


def _match_any(text: str, cues: list[str], weight: float, name: str, reason: str) -> list[IntentSignal]:
    signals: list[IntentSignal] = []
    for cue in cues:
        if cue in text:
            signals.append(IntentSignal(name=name, matched_text=cue, weight=weight, reason=reason))
    return signals


def classify_intent(message: str) -> IntentResult:
    _original, normalized = normalize_message(message)

    if not normalized:
        return IntentResult(primary_intent=IntentType.EMPTY, confidence=1.0, reasons=['Message is empty'])
    if normalized.startswith('/'):
        return IntentResult(primary_intent=IntentType.COMMAND, confidence=1.0, reasons=['Slash command'])

    doc_list_signals = _match_any(normalized, DOCUMENT_LIST_CUES, 0.9, 'document_list', 'Explicit document listing cue')
    doc_owner_signals = _match_any(normalized, DOCUMENT_OWNERSHIP_CUES, 0.55, 'document', 'Ownership/document scope cue')
    doc_query_signals = _match_any(normalized, DOCUMENT_QUERY_CUES, 0.35, 'document', 'Document query phrasing')
    system_signals = _match_any(normalized, SYSTEM_CUES, 0.60, 'system', 'System/environment cue')
    general_signals = _match_any(normalized, GENERAL_KNOWLEDGE_CUES, 0.30, 'general', 'General knowledge phrasing')
    chat_signals = _match_any(normalized, CHAT_CUES, 0.25, 'chat', 'Conversational cue')

    scores = {
        IntentType.DOCUMENT_LIST: sum(s.weight for s in doc_list_signals),
        IntentType.DOCUMENT: sum(s.weight for s in doc_owner_signals + doc_query_signals),
        IntentType.SYSTEM: sum(s.weight for s in system_signals),
        IntentType.GENERAL: sum(s.weight for s in general_signals),
        IntentType.CHAT: sum(s.weight for s in chat_signals),
    }

    if scores[IntentType.DOCUMENT_LIST] >= 0.90:
        signals = doc_list_signals
        return IntentResult(
            primary_intent=IntentType.DOCUMENT_LIST,
            confidence=0.99,
            signals=signals,
            use_rag=False,
            use_tools=False,
            require_grounding=True,
            allow_general_fallback=False,
            retrieval_mode='document-list',
            reasons=[s.reason for s in signals],
        )

    if scores[IntentType.DOCUMENT] >= 0.65 and scores[IntentType.DOCUMENT] > scores[IntentType.GENERAL] + 0.15:
        signals = doc_owner_signals + doc_query_signals
        return IntentResult(
            primary_intent=IntentType.DOCUMENT,
            confidence=min(0.99, scores[IntentType.DOCUMENT]),
            signals=signals,
            use_rag=True,
            use_tools=False,
            require_grounding=True,
            allow_general_fallback=False,
            reasons=[s.reason for s in signals],
        )

    if scores[IntentType.SYSTEM] >= 0.60:
        signals = system_signals
        return IntentResult(
            primary_intent=IntentType.SYSTEM,
            confidence=min(0.95, scores[IntentType.SYSTEM]),
            signals=signals,
            use_rag=False,
            use_tools=True,
            require_grounding=False,
            allow_general_fallback=True,
            reasons=[s.reason for s in signals],
        )

    if scores[IntentType.GENERAL] >= 0.25:
        signals = general_signals
        return IntentResult(
            primary_intent=IntentType.GENERAL,
            confidence=min(0.90, max(scores[IntentType.GENERAL], 0.60)),
            signals=signals,
            use_rag=False,
            use_tools=False,
            require_grounding=False,
            allow_general_fallback=True,
            reasons=[s.reason for s in signals] or ['Defaulted to general knowledge'],
        )

    if scores[IntentType.CHAT] >= 0.25:
        signals = chat_signals
        return IntentResult(
            primary_intent=IntentType.CHAT,
            confidence=0.70,
            signals=signals,
            use_rag=False,
            use_tools=False,
            require_grounding=False,
            allow_general_fallback=True,
            reasons=[s.reason for s in signals],
        )

    return IntentResult(
        primary_intent=IntentType.GENERAL,
        confidence=0.55,
        signals=[],
        use_rag=False,
        use_tools=False,
        require_grounding=False,
        allow_general_fallback=True,
        reasons=['No strong routing cues detected; defaulted to general knowledge'],
    )
