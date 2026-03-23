from __future__ import annotations

from dataclasses import dataclass

from aster.engine.models.command import Command
from aster.engine.models.events import SystemEvent, SystemEventType
from aster.engine.models.participant import Participant, SessionRole
from aster.engine.runtime.command_parser import CommandParser
from aster.engine.services.participant_service import ParticipantService
from aster.engine.services.role_service import RoleService
from aster.engine.services.session_service import SessionService
from aster.engine.services.tool_service import ToolService
from aster.engine.services.transcript_service import TranscriptService


@dataclass(slots=True)
class CommandResult:
    ok: bool
    message: str
    close_session: bool = False
    metadata: dict | None = None


class CommandService:
    def __init__(
        self,
        parser: CommandParser,
        session_service: SessionService,
        participant_service: ParticipantService,
        role_service: RoleService,
        transcript_service: TranscriptService,
        identity_service,
        tool_service: ToolService,
    ) -> None:
        self.parser = parser
        self.session_service = session_service
        self.participant_service = participant_service
        self.role_service = role_service
        self.transcript_service = transcript_service
        self.identity_service = identity_service
        self.tool_service = tool_service

    def is_command(self, text: str) -> bool:
        return self.parser.is_command(text)

    def parse(self, text: str) -> Command:
        return self.parser.parse(text)

    def execute(self, actor: Participant, command: Command) -> CommandResult:
        name = command.name
        if name == 'join':
            return self._cmd_join(actor, command)
        if name == 'leave':
            return self._cmd_leave(actor)
        if name == 'participants':
            return self._cmd_participants(actor)
        if name == 'session':
            return self._cmd_session(actor)
        if name == 'role':
            return self._cmd_role(actor, command)
        if name == 'kick':
            return self._cmd_kick(actor, command)
        if name == 'files':
            return self._cmd_files(actor)
        if name == 'policy':
            return self._cmd_policy(actor)
        if name == 'whoami':
            return self._cmd_whoami(actor)
        if name == 'help':
            return self._cmd_help()
        return CommandResult(ok=False, message=f'Unknown command: /{command.name}')

    def _emit_command_event(self, actor: Participant, message: str, metadata: dict | None = None) -> None:
        session = self.session_service.get_session(actor.session_id)
        if session is None:
            return
        self.transcript_service.append_system_event(
            session,
            SystemEvent(
                event_type=SystemEventType.COMMAND,
                message=message,
                metadata=metadata or {},
            ),
        )

    def _cmd_join(self, actor: Participant, command: Command) -> CommandResult:
        if not command.args or not command.args[0].strip():
            return CommandResult(ok=False, message='Usage: /join <session_id>')
        new_session_id = command.args[0].strip()
        old_session_id = actor.session_id
        new_session = self.session_service.switch_session(actor, new_session_id)
        self._emit_command_event(
            actor,
            f"{actor.identity_id} switched from '{old_session_id}' to '{new_session_id}'.",
            metadata={
                'participant_id': actor.participant_id,
                'old_session_id': old_session_id,
                'new_session_id': new_session_id,
            },
        )
        return CommandResult(ok=True, message=f"Joined session '{new_session.session_id}'.", metadata={'session_id': new_session.session_id})

    def _cmd_leave(self, actor: Participant) -> CommandResult:
        old_session_id = actor.session_id
        self.session_service.leave_session(actor)
        return CommandResult(ok=True, message=f"Left session '{old_session_id}'.", metadata={'old_session_id': old_session_id})

    def _cmd_participants(self, actor: Participant) -> CommandResult:
        if not self.role_service.can_view_session(actor):
            return CommandResult(ok=False, message='Permission denied.')
        participants = self.participant_service.list_session_participants(actor.session_id)
        if not participants:
            return CommandResult(ok=True, message='No participants in session.')
        lines = ['Participants:']
        for p in participants:
            lines.append(f"- {p.identity_id} [{p.participant_type.value}] role={p.role.value} id={p.participant_id}")
        return CommandResult(ok=True, message='\n'.join(lines))

    def _cmd_session(self, actor: Participant) -> CommandResult:
        if not self.role_service.can_view_session(actor):
            return CommandResult(ok=False, message='Permission denied.')
        session = self.session_service.get_session(actor.session_id)
        if session is None:
            return CommandResult(ok=False, message='No active session.')
        lines = [
            f'Session: {session.session_id}',
            f'State: {session.state.value}',
            f'Participants: {len(session.participant_ids)}',
            f'Required roles: {session.required_roles}',
            f'Role occupancy: {session.role_occupancy}',
        ]
        if session.close_reason:
            lines.append(f'Close reason: {session.close_reason}')
        return CommandResult(ok=True, message='\n'.join(lines))

    def _cmd_role(self, actor: Participant, command: Command) -> CommandResult:
        if not command.args:
            return CommandResult(ok=False, message='Usage: /role accept <role> OR /role transfer <role> <participant_id>')
        sub = command.args[0].lower()
        if sub == 'accept':
            return self._cmd_role_accept(actor, command.args[1:])
        if sub == 'transfer':
            return self._cmd_role_transfer(actor, command.args[1:])
        return CommandResult(ok=False, message='Usage: /role accept <role> OR /role transfer <role> <participant_id>')

    def _cmd_role_accept(self, actor: Participant, args: list[str]) -> CommandResult:
        if not args:
            return CommandResult(ok=False, message='Usage: /role accept <role>')
        try:
            target_role = SessionRole(args[0].lower())
        except ValueError:
            return CommandResult(ok=False, message=f'Invalid role: {args[0].lower()}')
        self.role_service.assign_role(actor, target_role)
        session = self.session_service.get_session(actor.session_id)
        if session is not None:
            self.session_service.recompute_role_occupancy(session)
            self.session_service.validate_session(session)
        self._emit_command_event(actor, f"{actor.identity_id} accepted role '{target_role.value}'.", metadata={'participant_id': actor.participant_id, 'role': target_role.value})
        return CommandResult(ok=True, message=f"Role updated to '{target_role.value}'.")

    def _cmd_role_transfer(self, actor: Participant, args: list[str]) -> CommandResult:
        if len(args) < 2:
            return CommandResult(ok=False, message='Usage: /role transfer <role> <participant_id>')
        try:
            target_role = SessionRole(args[0].lower())
        except ValueError:
            return CommandResult(ok=False, message=f'Invalid role: {args[0].lower()}')
        if target_role == SessionRole.HOST and not self.role_service.can_transfer_host(actor):
            return CommandResult(ok=False, message='Permission denied.')
        target = self.participant_service.get_participant(args[1])
        if target is None:
            return CommandResult(ok=False, message='Target participant not found.')
        if target.session_id != actor.session_id:
            return CommandResult(ok=False, message='Target is not in your current session.')
        self.role_service.assign_role(target, target_role)
        if target_role == SessionRole.HOST:
            self.role_service.assign_role(actor, SessionRole.MODERATOR)
        session = self.session_service.get_session(actor.session_id)
        if session is not None:
            self.session_service.recompute_role_occupancy(session)
            self.session_service.validate_session(session)
        self._emit_command_event(
            actor,
            f"{actor.identity_id} transferred role '{target_role.value}' to {target.identity_id}.",
            metadata={
                'from_participant_id': actor.participant_id,
                'to_participant_id': target.participant_id,
                'role': target_role.value,
            },
        )
        return CommandResult(ok=True, message=f"Transferred role '{target_role.value}' to participant '{target.participant_id}'.")

    def _cmd_kick(self, actor: Participant, command: Command) -> CommandResult:
        if not self.role_service.can_kick(actor):
            return CommandResult(ok=False, message='Permission denied.')
        if not command.args:
            return CommandResult(ok=False, message='Usage: /kick <participant_id>')
        target = self.participant_service.get_participant(command.args[0])
        if target is None:
            return CommandResult(ok=False, message='Target participant not found.')
        if target.session_id != actor.session_id:
            return CommandResult(ok=False, message='Target is not in your current session.')
        self.session_service.leave_session(target)
        self.participant_service.remove_participant(target.participant_id)
        self._emit_command_event(
            actor,
            f"{target.identity_id} was kicked by {actor.identity_id}.",
            metadata={
                'actor_participant_id': actor.participant_id,
                'target_participant_id': target.participant_id,
            },
        )
        return CommandResult(ok=True, message=f"Kicked participant '{target.participant_id}'.")

    def _cmd_files(self, actor: Participant) -> CommandResult:
        try:
            identity = self.identity_service.get_identity(actor.identity_id)
        except Exception as exc:
            return CommandResult(ok=False, message=f'Identity load failed: {exc}')
        result = self.tool_service.invoke(tool_id='files_tool', participant=actor, identity=identity, args={})
        return CommandResult(ok=result.ok, message=result.content, metadata=result.metadata)

    def _cmd_policy(self, actor: Participant) -> CommandResult:
        session = self.session_service.get_session(actor.session_id)
        if session is None:
            return CommandResult(ok=False, message='No active session.')
        return CommandResult(
            ok=True,
            message='Policy summary:\n- Commands are deterministic\n- Sessions are ephemeral\n- Immediate close on missing required role\n- Read-only tools only\n',
        )

    def _cmd_whoami(self, actor: Participant) -> CommandResult:
        return CommandResult(
            ok=True,
            message=(
                f'participant_id={actor.participant_id}\n'
                f'identity_id={actor.identity_id}\n'
                f'type={actor.participant_type.value}\n'
                f'role={actor.role.value}\n'
                f'session_id={actor.session_id}'
            ),
        )

    def _cmd_help(self) -> CommandResult:
        return CommandResult(
            ok=True,
            message=(
                'Commands:\n'
                '/join <session_id>\n'
                '/leave\n'
                '/participants\n'
                '/session\n'
                '/role accept <role>\n'
                '/role transfer <role> <participant_id>\n'
                '/kick <participant_id>\n'
                '/files\n'
                '/policy\n'
                '/whoami\n'
                '/help'
            ),
        )
