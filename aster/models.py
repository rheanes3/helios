from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field

from .settings import DEFAULT_ASSISTANT_NAME, DEFAULT_INDEXER_URL, MAX_PLANNER_STEPS, MAX_SESSION_TOKENS, MAX_TOOL_CALLS


class ConnectRequest(BaseModel):
    session_id: str | None = None
    user_label: str | None = None
    assistant_name: str | None = None
    indexer_url: str | None = None
    client_version: str | None = None


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None
    use_rag: bool = True
    debug_rag: bool = False
    reading_level: int = 6
    brevity: str = "brief"
    max_output_tokens: int = 480
    temperature: float = 0.2
    system_context: dict[str, Any] | None = None
    indexer_url: str | None = None
    assistant_name: str | None = None
    metadata: dict[str, Any] | None = None


class FlushRequest(BaseModel):
    session_id: str | None = None


@dataclass
class SessionState:
    session_id: str
    user_label: str = "local-user"
    assistant_name: str = DEFAULT_ASSISTANT_NAME
    indexer_url: str = DEFAULT_INDEXER_URL
    history: list[dict[str, str]] = field(default_factory=list)
    summary: str = ""
    episodic_summaries: list[str] = field(default_factory=list)
    token_budget: int = MAX_SESSION_TOKENS
    created_ts: float = field(default_factory=time.time)
    last_seen_ts: float = field(default_factory=time.time)
    last_summary_ts: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)

    def touch(self) -> None:
        self.last_seen_ts = time.time()


class PlannerAction(BaseModel):
    action: Literal["answer", "call_tool", "ask_user"]
    response: str | None = None
    question: str | None = None
    tool_name: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    reason: str | None = None


@dataclass
class ToolLoopState:
    max_steps: int = MAX_PLANNER_STEPS
    max_tool_calls: int = MAX_TOOL_CALLS
    step_count: int = 0
    tool_calls: int = 0
    seen_calls: set[str] = field(default_factory=set)
    observations: list[dict[str, Any]] = field(default_factory=list)
    planner_errors: list[str] = field(default_factory=list)
