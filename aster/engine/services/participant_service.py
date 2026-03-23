from __future__ import annotations

from uuid import uuid4

from aster.engine.models.participant import AIPrivateMemory, Participant, ParticipantType, SessionRole
from aster.engine.runtime.participant_registry import ParticipantRegistry


class ParticipantService:
    def __init__(self, participant_registry: ParticipantRegistry) -> None:
        self.participant_registry = participant_registry

    def create_participant(self, identity_id: str, participant_type: ParticipantType, session_id: str, role: SessionRole, metadata: dict | None = None) -> Participant:
        participant = Participant(participant_id=str(uuid4()), identity_id=identity_id, participant_type=participant_type, session_id=session_id, role=role, ai_private_memory=(AIPrivateMemory() if participant_type == ParticipantType.AI else None), metadata=metadata or {})
        self.participant_registry.put(participant)
        return participant

    def get_participant(self, participant_id: str) -> Participant | None:
        return self.participant_registry.get(participant_id)

    def list_session_participants(self, session_id: str) -> list[Participant]:
        return self.participant_registry.list_by_session(session_id)

    def remove_participant(self, participant_id: str) -> None:
        self.participant_registry.delete(participant_id)

    def move_participant_to_session(self, participant: Participant, new_session_id: str) -> Participant:
        participant.session_id = new_session_id
        participant.touch()
        self.participant_registry.put(participant)
        return participant
