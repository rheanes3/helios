from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ToolMode(str, Enum):
    SESSION = 'session'
    IDENTITY_INTERNAL = 'identity_internal'
    BOTH = 'both'


@dataclass(slots=True)
class ToolDefinition:
    tool_id: str
    name: str
    category: str
    mode: ToolMode
    read_only: bool = True
    sensitive: bool = False
    allowed_roles: list[str] = field(default_factory=list)
    handler_ref: str = ''
    metadata: dict[str, Any] = field(default_factory=dict)
