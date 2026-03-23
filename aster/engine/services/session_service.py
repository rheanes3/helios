from __future__ import annotations

from aster.engine.models.events import SystemEvent, SystemEventType
from aster.engine.models.participant import Participant, ParticipantType, SessionRole
from aster.engine.models.session import Session, SessionState
from aster.engine.runtime.participant_registry import ParticipantRegistry
from aster.engine.runtime.session_registry import SessionRegistry
from aster.engine.services.transcript_service import TranscriptService


class SessionService:
    def __init__(self, session_registry: SessionRegistry, participant_registry: ParticipantRegistry, transcript_service: TranscriptService) -> None:
        self.session_registry = session_registry
        self.participant_registry = participant_registry
        self.transcript_service = transcript_service

    def get_session(self, session_id: str) -> Session | None:
        return self.session_registry.get(session_id)

    def get_or_create_session(self, session_id: str, required_roles: dict[str, int | str] | None = None, assistant_name: str | None = None, indexer_url: str | None = None, metadata: dict | None = None) -> Session:
        existing = self.session_registry.get(session_id)
        if existing is not None:
            if assistant_name:
                existing.assistant_name = assistant_name
            if indexer_url:
                existing.indexer_url = indexer_url
            if metadata:
                merged = dict(existing.metadata)
                merged.update(metadata)
                existing.metadata = merged
            existing.touch()
            return existing
        session = Session(session_id=session_id, required_roles=required_roles or {'user': 1}, assistant_name=assistant_name or 'Aster', indexer_url=indexer_url or 'http://127.0.0.1:8713', metadata=metadata or {})
        self.session_registry.put(session)
        self.transcript_service.append_system_event(session, SystemEvent(event_type=SystemEventType.SESSION_CREATED, message=f"Session '{session_id}' created."))
        return session

    def join_session(self, session: Session, participant: Participant) -> Session:
        if participant.participant_id not in session.participant_ids:
            session.participant_ids.append(participant.participant_id)
        self._recompute_role_occupancy(session)
        session.touch()
        self.transcript_service.append_system_event(session, SystemEvent(event_type=SystemEventType.PARTICIPANT_JOINED, message=f"{participant.identity_id} joined session '{session.session_id}' as {participant.role.value}.", metadata={'participant_id': participant.participant_id, 'role': participant.role.value, 'participant_type': participant.participant_type.value}))
        return session

    def leave_session(self, participant: Participant) -> Session | None:
        session = self.session_registry.get(participant.session_id)
        if session is None:
            return None
        if participant.participant_id in session.participant_ids:
            session.participant_ids.remove(participant.participant_id)
        self.transcript_service.append_system_event(session, SystemEvent(event_type=SystemEventType.PARTICIPANT_LEFT, message=f"{participant.identity_id} left session '{session.session_id}'.", metadata={'participant_id': participant.participant_id}))
        self._recompute_role_occupancy(session)
        self.validate_session(session)
        session.touch()
        return session

    def switch_session(self, participant: Participant, new_session_id: str) -> Session:
        old_session = self.session_registry.get(participant.session_id)
        if old_session is not None:
            self.leave_session(participant)
        participant.session_id = new_session_id
        participant.touch()
        new_session = self.get_or_create_session(new_session_id)
        self.join_session(new_session, participant)
        return new_session

    def validate_session(self, session: Session) -> bool:
        if not session.participant_ids:
            self.close_session(session, 'No participants remain.')
            return False
        missing_roles = self._missing_required_roles(session)
        if missing_roles:
            session.state = SessionState.CLOSING
            session.close_reason = 'Missing required role(s): ' + ', '.join(missing_roles)
            session.touch()
            self.transcript_service.append_system_event(session, SystemEvent(event_type=SystemEventType.ROLE_MISSING, message=f"Session '{session.session_id}' is missing required role(s): {', '.join(missing_roles)}.", metadata={'missing_roles': missing_roles}))
            self.close_session(session, session.close_reason or 'Session invalid.')
            return False
        session.state = SessionState.ACTIVE
        session.close_reason = None
        session.touch()
        return True

    def close_session(self, session: Session, reason: str) -> None:
        session.state = SessionState.CLOSED
        session.close_reason = reason
        session.touch()
        self.transcript_service.append_system_event(session, SystemEvent(event_type=SystemEventType.SESSION_CLOSED, message=f"Session '{session.session_id}' closed: {reason}", metadata={'reason': reason}))
        self.session_registry.delete(session.session_id)

    def assign_first_human_host_if_needed(self, session: Session, participant_type: ParticipantType, current_role: SessionRole | None) -> SessionRole:
        if current_role is not None:
            return current_role
        # v1 keeps participant semantics intentionally simple: humans join as users,
        # while the primary AI may occupy the host role for session orchestration.
        return SessionRole.USER

    def recompute_role_occupancy(self, session: Session) -> None:
        self._recompute_role_occupancy(session)
        session.touch()

    def _recompute_role_occupancy(self, session: Session) -> None:
        participants = self.participant_registry.list_by_session(session.session_id)
        session.role_occupancy = {'host': 0, 'moderator': 0, 'user': 0}
        for p in participants:
            if p.role == SessionRole.HOST:
                session.role_occupancy['host'] += 1
                session.role_occupancy['moderator'] += 1
                session.role_occupancy['user'] += 1
            elif p.role == SessionRole.MODERATOR:
                session.role_occupancy['moderator'] += 1
                session.role_occupancy['user'] += 1
            elif p.role == SessionRole.USER:
                session.role_occupancy['user'] += 1

    def _missing_required_roles(self, session: Session) -> list[str]:
        missing: list[str] = []
        for role_name, required in session.required_roles.items():
            if required == '*':
                continue
            required_count = int(required)
            current_count = session.role_occupancy.get(role_name, 0)
            if current_count < required_count:
                missing.append(role_name)
        return missing
