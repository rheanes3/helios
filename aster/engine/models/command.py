from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class Command:
    raw: str
    name: str
    args: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
