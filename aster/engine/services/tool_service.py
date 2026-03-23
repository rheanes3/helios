from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from aster.engine.models.identity import BaseIdentity
from aster.engine.models.participant import Participant, SessionRole
from aster.engine.models.tool import ToolDefinition, ToolMode
from aster.engine.services.policy_service import PolicyService
from aster.engine.services.session_service import SessionService
from aster.engine.services.transcript_service import TranscriptService


@dataclass(slots=True)
class ToolResult:
    ok: bool
    content: str
    metadata: dict | None = None


class ToolService:
    def __init__(self, config_loader, policy_service: PolicyService, session_service: SessionService, transcript_service: TranscriptService) -> None:
        self.config_loader = config_loader
        self.policy_service = policy_service
        self.session_service = session_service
        self.transcript_service = transcript_service
        self._tools = self.config_loader.load_tools()
        self._handlers: dict[str, Callable[..., ToolResult]] = {}

    def reload(self) -> None:
        self._tools = self.config_loader.load_tools()

    def register_handler(self, tool_id: str, handler: Callable[..., ToolResult]) -> None:
        self._handlers[tool_id] = handler

    def get_tool(self, tool_id: str) -> ToolDefinition:
        data = self._tools.get(tool_id)
        if data is None:
            raise KeyError(f'Tool not found: {tool_id}')
        return ToolDefinition(tool_id=data['tool_id'], name=data.get('name', data['tool_id']), category=data.get('category', 'unknown'), mode=ToolMode(data.get('mode', 'session')), read_only=data.get('read_only', True), sensitive=data.get('sensitive', False), allowed_roles=data.get('allowed_roles', []), handler_ref=data.get('handler_ref', ''), metadata=data.get('metadata', {}))

    def can_invoke(self, participant: Participant, identity: BaseIdentity, tool_id: str, system_policy_ids: list[str] | None = None) -> tuple[bool, str]:
        session = self.session_service.get_session(participant.session_id)
        if session is None:
            return False, 'No active session.'
        try:
            tool = self.get_tool(tool_id)
        except KeyError:
            return False, f'Unknown tool: {tool_id}'
        if not tool.read_only:
            return False, 'Non-read-only tools are not allowed in Phase I.'
        if tool.allowed_roles and participant.role.value not in tool.allowed_roles:
            return False, 'Your role is not allowed to invoke this tool.'
        effective_policy = self.policy_service.resolve_for_participant(participant=participant, session=session, identity=identity, system_policy_ids=system_policy_ids)
        allow_sensitive = self.policy_service.get_rule(effective_policy, 'allow_sensitive_tool_requests', True)
        if tool.sensitive and not allow_sensitive:
            return False, 'Sensitive tool requests are disabled by policy.'
        if tool.sensitive and participant.role not in (SessionRole.HOST, SessionRole.MODERATOR):
            return False, 'Sensitive tools require moderator or host approval in Phase I.'
        return True, 'ok'

    def invoke(self, tool_id: str, participant: Participant, identity: BaseIdentity, args: dict | None = None, system_policy_ids: list[str] | None = None, write_transcript: bool = True) -> ToolResult:
        allowed, reason = self.can_invoke(participant=participant, identity=identity, tool_id=tool_id, system_policy_ids=system_policy_ids)
        if not allowed:
            return ToolResult(ok=False, content=reason)
        handler = self._handlers.get(tool_id)
        if handler is None:
            return ToolResult(ok=False, content=f"Tool handler not registered for '{tool_id}'.")
        session = self.session_service.get_session(participant.session_id)
        if session is None:
            return ToolResult(ok=False, content='No active session.')
        result = handler(tool_id=tool_id, participant=participant, identity=identity, session=session, args=args or {})
        if write_transcript:
            self.transcript_service.append_tool_entry(session=session, participant_id=participant.participant_id, content=result.content, metadata={'tool_id': tool_id, 'ok': result.ok, **(result.metadata or {})})
        return result
