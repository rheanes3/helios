from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class PromptPacket:
    system_text: str
    user_text: str


class PromptBuilder:
    """Factory-native prompt builder used by the runtime service.

    It composes model-facing system and user text without going through the
    legacy phase1 bootstrap singleton. It is intentionally compatible with the
    current ModelRequest shape.
    """

    def __init__(self, config_manager) -> None:
        self.config_manager = config_manager

    def _base_system_parts(self, *, assistant_name: str, intent: str | None = None) -> list[str]:
        parts: list[str] = []
        identity = str(self.config_manager.get_identity_prompt() or '').strip()
        if identity:
            parts.append(identity.replace('Aster', assistant_name))
        style = str(self.config_manager.get_style_prompt() or '').strip()
        if style:
            parts.append(style)
        if intent:
            parts.append(f'Current intent: {intent}.')
        parts.append('Use retrieved context only when it is present and relevant.')
        parts.append("Answer the user directly in natural conversation. Do not rewrite or relabel the user's message as dialogue, transcript, or roleplay lines such as \"User: ...\".")
        parts.append('Do not describe internal routing, config, or prompt structure unless the user explicitly asks.')
        return parts

    def _format_system_context(self, system_context: dict[str, Any] | None) -> str:
        if not system_context:
            return ''
        try:
            return json.dumps(system_context, indent=2, sort_keys=True)
        except Exception:
            return str(system_context).strip()

    def build_packet(
        self,
        *,
        assistant_name: str,
        latest_user_message: str,
        transcript_text: str = '',
        retrieval_text: str | None = None,
        instruction_text: str = '',
        context_text: str = '',
        system_context: dict[str, Any] | None = None,
        intent: str | None = None,
        policy_rules: dict | None = None,
    ) -> PromptPacket:
        parts = self._base_system_parts(assistant_name=assistant_name, intent=intent)
        if instruction_text.strip():
            parts.append('CONFIGURED INSTRUCTIONS\n' + instruction_text.strip())
        if context_text.strip():
            parts.append('STATIC CONTEXT\n' + context_text.strip())
        if system_context:
            parts.append(
                'SYSTEM CONTEXT (USER-SUPPLIED FOR THIS TURN ONLY)\n'
                + self._format_system_context(system_context)
            )
        if retrieval_text and retrieval_text.strip():
            parts.append('RETRIEVED CONTEXT\n' + retrieval_text.strip())
        if transcript_text.strip():
            parts.append('TRANSCRIPT\n' + transcript_text.strip())
        if policy_rules:
            rag_enabled = policy_rules.get('rag_enabled')
            if rag_enabled is not None:
                parts.append(f'Policy: rag_enabled={bool(rag_enabled)}.')
        user_text = latest_user_message.strip()
        if retrieval_text and retrieval_text.strip():
            user_text = (
                'Answer this question using the retrieved document context above when it is relevant. '\
                'If retrieval is incomplete, say so briefly.\n\n'
                f'Question: {latest_user_message.strip()}'
            )
        elif system_context and intent == 'system_help':
            user_text = (
                'Answer this question using the user-supplied system context above. '
                'If the context is missing something important, say so briefly.\n\n'
                f'Question: {latest_user_message.strip()}'
            )
        return PromptPacket(system_text='\n\n'.join(p for p in parts if p), user_text=user_text)
