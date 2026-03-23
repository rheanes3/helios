from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class ModelRequest:
    session_id: str
    model_id: str
    provider: str
    model_name: str
    system_text: str = ''
    user_text: str = ''
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ModelResponse:
    ok: bool
    text: str
    metadata: dict[str, Any] = field(default_factory=dict)
