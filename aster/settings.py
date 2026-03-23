from __future__ import annotations

import logging
import os

APP_NAME = "aster-system-agent"
DEFAULT_OLLAMA_URL = os.environ.get("GNOME_AI_OLLAMA_URL", "http://127.0.0.1:11434")
DEFAULT_MODEL = os.environ.get("GNOME_AI_MODEL", "llama3.2:1b")
DEFAULT_ASSISTANT_NAME = os.environ.get("GNOME_AI_ASSISTANT_NAME", "Aster")
DEFAULT_INDEXER_URL = os.environ.get("GNOME_AI_INDEXER_URL", "http://127.0.0.1:8713")
MAX_SESSION_MESSAGES = int(os.environ.get("GNOME_AI_SESSION_MESSAGES", "16"))
MAX_SESSION_TOKENS = int(os.environ.get("GNOME_AI_SESSION_TOKENS", "4000"))
MAX_SESSIONS = int(os.environ.get("GNOME_AI_MAX_SESSIONS", "200"))
SESSION_IDLE_TTL_SEC = int(os.environ.get("GNOME_AI_SESSION_IDLE_TTL_SEC", str(60 * 60 * 12)))
REQUEST_TIMEOUT_SEC = int(os.environ.get("GNOME_AI_REQUEST_TIMEOUT_SEC", "300"))
SESSION_CLEANUP_INTERVAL_SEC = int(os.environ.get("GNOME_AI_SESSION_CLEANUP_INTERVAL_SEC", "300"))
MAX_EPISODIC_SUMMARIES = int(os.environ.get("GNOME_AI_MAX_EPISODIC_SUMMARIES", "6"))
MAX_METADATA_KEYS = int(os.environ.get("GNOME_AI_MAX_METADATA_KEYS", "32"))
MAX_PLANNER_STEPS = 4
MAX_TOOL_CALLS = 2
PLANNER_MODEL_TEMPERATURE = 0.0
SYSTEM_PREFIXES = ("@system", "/system", "/sys", "@sys")
DOC_PREFIXES = ("@docs", "@files", "/files", "/rag", "/docs", "/searchdocs")

logging.basicConfig(
    level=os.environ.get("GNOME_AI_LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger(APP_NAME)
