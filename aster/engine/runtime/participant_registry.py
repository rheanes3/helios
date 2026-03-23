from __future__ import annotations

from collections.abc import Iterable

from aster.engine.models.participant import Participant


class ParticipantRegistry:
    def __init__(self) -> None:
        self._participants: dict[str, Participant] = {}

    def get(self, participant_id: str) -> Participant | None:
        return self._participants.get(participant_id)

    def put(self, participant: Participant) -> Participant:
        self._participants[participant.participant_id] = participant
        return participant

    def delete(self, participant_id: str) -> None:
        self._participants.pop(participant_id, None)

    def list_by_session(self, session_id: str) -> list[Participant]:
        return [p for p in self._participants.values() if p.session_id == session_id]

    def values(self) -> Iterable[Participant]:
        return self._participants.values()
