from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class BaseIdentity:
    identity_id: str
    identity_type: str
    display_name: str
    tool_refs: list[str] = field(default_factory=list)
    policy_refs: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class HumanIdentity:
    identity_id: str
    identity_type: str = 'human'
    display_name: str = 'User'
    tool_refs: list[str] = field(default_factory=list)
    policy_refs: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    command_profile: str | None = None


@dataclass(slots=True)
class AIIdentity:
    identity_id: str
    identity_type: str = 'ai'
    display_name: str = 'Aster'
    tool_refs: list[str] = field(default_factory=list)
    policy_refs: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    model_ref: str = 'default_model'
    instruction_layer_refs: list[str] = field(default_factory=list)
    context_layer_refs: list[str] = field(default_factory=list)
    routing_profile: str | None = None
    memory_profile: str | None = None
    style_profile: str | None = None


@dataclass(slots=True)
class ModelDefinition:
    model_id: str
    provider: str
    model_name: str
    endpoint: str | None = None
    timeout_seconds: int = 120
    max_context_tokens: int | None = None
    capabilities: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class InstructionLayer:
    layer_id: str
    kind: str
    content: str
    priority: int = 100
    enabled: bool = True


@dataclass(slots=True)
class ContextLayer:
    context_id: str
    kind: str
    content: str | None = None
    source: str | None = None
    priority: int = 100
    enabled: bool = True
    merge_strategy: str = 'append'
