from __future__ import annotations

import json
from typing import Any


def event(name: str, body: dict[str, Any]) -> str:
    return f"event: {name}\ndata: {json.dumps(body, ensure_ascii=False)}\n\n"


def comment(body: str = 'keep-alive') -> str:
    return f": {body}\n\n"
