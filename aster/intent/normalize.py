from __future__ import annotations

import re


def normalize_message(message: str) -> tuple[str, str]:
    original = message or ''
    normalized = original.strip().lower()
    normalized = re.sub(r'\s+', ' ', normalized)
    return original, normalized
