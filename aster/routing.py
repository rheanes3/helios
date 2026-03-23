from __future__ import annotations

from typing import Any

from .settings import DOC_PREFIXES, SYSTEM_PREFIXES


def sanitize_text(text: str) -> str:
    return (text or "").strip()


def normalize_message(text: str) -> str:
    cleaned = sanitize_text(text)
    lowered = cleaned.lower()
    for prefix in SYSTEM_PREFIXES + DOC_PREFIXES:
        if lowered.startswith(prefix):
            return cleaned[len(prefix):].strip() or cleaned
    return cleaned




def extract_system_context(system_context: Any, metadata: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Return the effective per-request system context.

    Helios treats system context as a dedicated, ephemeral request field.
    Older clients may still place it under metadata['system_context'], so we
    accept that as a compatibility fallback.
    """
    if isinstance(system_context, dict) and system_context:
        return system_context
    if isinstance(metadata, dict):
        fallback = metadata.get('system_context')
        if isinstance(fallback, dict) and fallback:
            return fallback
    return None

def is_system_request(text: str, system_context: dict | None) -> bool:
    cleaned = sanitize_text(text).lower()
    return bool(system_context) or any(cleaned.startswith(prefix) for prefix in SYSTEM_PREFIXES)


def is_docs_request(text: str, use_rag: bool) -> bool:
    if not use_rag:
        return False
    cleaned = sanitize_text(text).lower()
    return any(cleaned.startswith(prefix) for prefix in DOC_PREFIXES)


def is_docs_listing_request(text: str) -> bool:
    cleaned = sanitize_text(text)
    lowered = cleaned.lower()
    direct_commands = {
        "/docs",
        "@docs",
        "/files",
        "@files",
        "list my documents",
        "list my docs",
        "show my documents",
        "show my docs",
        "what documents do i have",
        "what docs do i have",
        "what is in my /docs",
        "what's in my /docs",
        "what is in /docs",
        "what's in /docs",
    }
    if lowered in direct_commands:
        return True
    if lowered.startswith("/docs ") or lowered.startswith("@docs "):
        tail = lowered.split(" ", 1)[1].strip()
        if tail in {"", "list", "ls"}:
            return True
    listing_markers = (
        "list documents",
        "list docs",
        "show documents",
        "show docs",
        "which documents",
        "what documents",
        "what docs",
        "what is in my docs",
        "what's in my docs",
        "what is in docs",
        "what's in docs",
        "what is in my /docs",
        "what's in my /docs",
    )
    return any(marker in lowered for marker in listing_markers)
