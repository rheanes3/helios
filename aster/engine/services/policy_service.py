from __future__ import annotations

from aster.engine.models.identity import BaseIdentity
from aster.engine.models.participant import Participant
from aster.engine.models.policy import EffectivePolicy, PolicyDefinition
from aster.engine.models.session import Session


class PolicyService:
    def __init__(self, config_loader) -> None:
        self.config_loader = config_loader
        self.reload()

    def reload(self) -> None:
        self._policies = self.config_loader.load_policies()

    def get_policy(self, policy_id: str) -> PolicyDefinition:
        data = self._policies.get(policy_id)
        if data is None:
            raise KeyError(f'Policy not found: {policy_id}')
        return PolicyDefinition(policy_id=data['policy_id'], scope=data.get('scope', 'unknown'), priority=data.get('priority', 100), enabled=data.get('enabled', True), rules=data.get('rules', {}))

    def get_policies(self, policy_ids: list[str]) -> list[PolicyDefinition]:
        policies: list[PolicyDefinition] = []
        for policy_id in policy_ids:
            data = self._policies.get(policy_id)
            if data is None:
                continue
            policy = self.get_policy(policy_id)
            if policy.enabled:
                policies.append(policy)
        return sorted(policies, key=lambda x: x.priority)

    def resolve(self, system_policy_ids: list[str] | None = None, session: Session | None = None, identity: BaseIdentity | None = None) -> EffectivePolicy:
        resolved = EffectivePolicy()
        layers: list[PolicyDefinition] = []
        layers.extend(self.get_policies(system_policy_ids or []))
        if session is not None:
            layers.extend(self.get_policies(session.policy_refs))
        if identity is not None:
            layers.extend(self.get_policies(identity.policy_refs))
        for policy in layers:
            for key, value in policy.rules.items():
                resolved.rules[key] = value
            resolved.sources.append(policy.policy_id)
        return resolved

    def resolve_for_participant(self, participant: Participant, session: Session | None, identity: BaseIdentity | None, system_policy_ids: list[str] | None = None) -> EffectivePolicy:
        return self.resolve(system_policy_ids=system_policy_ids, session=session, identity=identity)

    def get_rule(self, effective_policy: EffectivePolicy, key: str, default=None):
        return effective_policy.get(key, default)
