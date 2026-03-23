from __future__ import annotations

from aster.engine.models.participant import Participant, SessionRole


class RoleService:
    _ROLE_ORDER: dict[SessionRole, int] = {SessionRole.USER: 1, SessionRole.MODERATOR: 2, SessionRole.HOST: 3}

    def has_role_or_higher(self, participant: Participant, required_role: SessionRole) -> bool:
        return self._ROLE_ORDER[participant.role] >= self._ROLE_ORDER[required_role]

    def assign_role(self, participant: Participant, new_role: SessionRole) -> Participant:
        participant.role = new_role
        participant.touch()
        return participant

    def can_kick(self, participant: Participant) -> bool:
        return self.has_role_or_higher(participant, SessionRole.HOST)

    def can_transfer_host(self, participant: Participant) -> bool:
        return self.has_role_or_higher(participant, SessionRole.HOST)

    def can_view_session(self, participant: Participant) -> bool:
        return self.has_role_or_higher(participant, SessionRole.USER)

    def can_leave(self, participant: Participant) -> bool:
        return True
