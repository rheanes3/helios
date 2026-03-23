from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class PolicyDefinition:
    policy_id: str
    scope: str
    priority: int = 100
    enabled: bool = True
    rules: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class EffectivePolicy:
    rules: dict[str, Any] = field(default_factory=dict)
    sources: list[str] = field(default_factory=list)

    def get(self, key: str, default: Any = None) -> Any:
        return self.rules.get(key, default)
