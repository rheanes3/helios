from __future__ import annotations

from dataclasses import dataclass

from .intent import IntentType, classify_intent


@dataclass(slots=True)
class RouteDecision:
    intent: str
    use_rag: bool = False
    use_system: bool = False
    retrieval_mode: str | None = None
    confidence: float = 0.0
    require_grounding: bool = False
    allow_general_fallback: bool = True
    reasons: list[str] | None = None


class IntentRouter:
    """Deterministic, inspectable intent router for the runtime."""

    def __init__(self, config_manager) -> None:
        self.config_manager = config_manager
        self.routing_flags = config_manager.get_routing_flags()

    def reload(self) -> None:
        self.routing_flags = self.config_manager.get_routing_flags()

    def route(self, text: str, *, use_rag: bool = True, system_context: dict | None = None) -> RouteDecision:
        result = classify_intent(text)

        intent_map = {
            IntentType.EMPTY: 'empty',
            IntentType.COMMAND: 'command',
            IntentType.DOCUMENT_LIST: 'documents_listing',
            IntentType.DOCUMENT: 'document_question',
            IntentType.SYSTEM: 'system_help',
            IntentType.CHAT: 'chat',
            IntentType.GENERAL: 'general',
            IntentType.UNKNOWN: 'general',
        }
        intent = intent_map.get(result.primary_intent, 'general')

        # External request flags still gate retrieval/tool use.
        resolved_use_rag = bool(use_rag and result.use_rag)
        resolved_use_system = bool(system_context or result.use_tools)

        # If system context is already provided, prefer system help.
        if system_context and intent not in {'command', 'empty'}:
            intent = 'system_help'
            resolved_use_system = True

        return RouteDecision(
            intent=intent,
            use_rag=resolved_use_rag,
            use_system=resolved_use_system,
            retrieval_mode=result.retrieval_mode,
            confidence=result.confidence,
            require_grounding=result.require_grounding,
            allow_general_fallback=result.allow_general_fallback,
            reasons=result.reasons,
        )
