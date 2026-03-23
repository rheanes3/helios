from __future__ import annotations
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import requests
from config_manager import ConfigManager
from .engine.adapters.base_model_adapter import BaseModelAdapter
from .engine.adapters.base_retrieval_adapter import BaseRetrievalAdapter
from .engine.adapters.http_indexer_retrieval_adapter import HttpIndexerRetrievalAdapter
from .engine.models.identity import AIIdentity, BaseIdentity, HumanIdentity, ModelDefinition
from .engine.models.model_io import ModelRequest, ModelResponse
from .engine.models.participant import ParticipantType, SessionRole
from .engine.models.retrieval_io import RetrievalRequest, RetrievalResponse
from .engine.runtime.command_parser import CommandParser
from .engine.runtime.event_emitter import EventEmitter
from .engine.runtime.participant_registry import ParticipantRegistry
from .engine.runtime.session_registry import SessionRegistry
from .engine.services.ai_runtime_service import AIRuntimeService
from .engine.services.command_service import CommandService
from .engine.services.model_adapter_service import ModelAdapterService
from .engine.services.participant_service import ParticipantService
from .engine.services.policy_service import PolicyService
from .engine.services.retrieval_service import RetrievalService
from .engine.services.role_service import RoleService
from .engine.services.session_service import SessionService
from .engine.services.tool_service import ToolResult, ToolService
from .engine.services.transcript_service import TranscriptService
from .intent_router import IntentRouter
from .prompt_builder import PromptBuilder
from .settings import (
    DEFAULT_ASSISTANT_NAME,
    DEFAULT_INDEXER_URL,
    DEFAULT_MODEL,
    DEFAULT_OLLAMA_URL,
    MAX_SESSIONS,
    REQUEST_TIMEOUT_SEC,
    SESSION_IDLE_TTL_SEC,
)


def _flatten_text_content(value: Any) -> str:
    if value is None:
        return ''
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                if item.strip():
                    parts.append(item.strip())
                continue
            if isinstance(item, dict):
                candidate = (
                    item.get('text')
                    or item.get('content')
                    or item.get('value')
                    or item.get('response')
                )
                flattened = _flatten_text_content(candidate)
                if flattened:
                    parts.append(flattened)
        return '\n'.join(part for part in parts if part).strip()
    if isinstance(value, dict):
        for key in ('text', 'content', 'value', 'response'):
            flattened = _flatten_text_content(value.get(key))
            if flattened:
                return flattened
    return str(value).strip()


def _extract_model_text(payload: dict[str, Any]) -> str:
    candidates = [
        (payload.get('message') or {}).get('content'),
        payload.get('response'),
        payload.get('output_text'),
        payload.get('generated_text'),
        payload.get('text'),
    ]

    choices = payload.get('choices')
    if isinstance(choices, list):
        for choice in choices:
            if not isinstance(choice, dict):
                continue
            candidates.extend([
                (choice.get('message') or {}).get('content'),
                choice.get('text'),
                choice.get('content'),
                choice.get('delta'),
            ])

    for candidate in candidates:
        flattened = _flatten_text_content(candidate)
        if flattened:
            return flattened
    return ''

class _RuntimeConfigBridge:
    """Small JSON-backed loader for policies and tools used by runtime services."""
    def __init__(self, config_root: str | Path) -> None:
        self.config_root = Path(config_root)
    def _load_json_dir(self, rel_dir: str) -> dict[str, dict[str, Any]]:
        directory = self.config_root / rel_dir
        result: dict[str, dict[str, Any]] = {}
        if not directory.exists():
            return result
        for path in sorted(directory.glob('*.json')):
            data = json.loads(path.read_text(encoding='utf-8'))
            obj_id = (
                data.get('policy_id')
                or data.get('tool_id')
                or data.get('role_name')
                or path.stem
            )
            result[obj_id] = data
        return result
    def load_policies(self) -> dict[str, dict[str, Any]]:
        return self._load_json_dir('policies')
    def load_tools(self) -> dict[str, dict[str, Any]]:
        return self._load_json_dir('tools')
class _RuntimeIdentityCatalog:
    """Runtime-local participant and model catalog.
    This removes the dependency on the old JSON identity/model directories and
    provides the default identities and model definition the current app uses.
    """
    def __init__(self, config_manager: ConfigManager) -> None:
        self.config_manager = config_manager
        self.reload()
    def reload(self) -> None:
        assistant_name = self.config_manager.get_assistant_name() or DEFAULT_ASSISTANT_NAME
        self._human_identity = HumanIdentity(
            identity_id='human_default',
            display_name='User',
            policy_refs=['human_default_policy'],
        )
        self._ai_identity = AIIdentity(
            identity_id='aster_default',
            display_name=assistant_name,
            tool_refs=['files_tool'],
            policy_refs=['ai_default_policy'],
            model_ref='runtime_default_model',
        )
        self._model = ModelDefinition(
            model_id='runtime_default_model',
            provider='runtime-direct',
            model_name=DEFAULT_MODEL,
            endpoint=DEFAULT_OLLAMA_URL,
            timeout_seconds=REQUEST_TIMEOUT_SEC,
            capabilities={'streaming': False},
        )
    def get_identity(self, identity_id: str) -> BaseIdentity:
        if identity_id == self._ai_identity.identity_id:
            return self._ai_identity
        if identity_id == self._human_identity.identity_id:
            return self._human_identity
        raise KeyError(f'Identity not found: {identity_id}')
    def get_ai_identity(self, identity_id: str) -> AIIdentity:
        if identity_id != self._ai_identity.identity_id:
            raise KeyError(f'AI identity not found: {identity_id}')
        return self._ai_identity
    def get_instruction_layers(self, layer_ids: list[str]) -> list[Any]:
        return []
    def get_context_layers(self, context_ids: list[str]) -> list[Any]:
        return []
    def get_model(self, model_id: str) -> ModelDefinition:
        if model_id != self._model.model_id:
            raise KeyError(f'Model not found: {model_id}')
        return self._model
class _DirectModelAdapter(BaseModelAdapter):
    def __init__(self, generate_fn) -> None:
        self.generate_fn = generate_fn
    def generate(self, request: ModelRequest) -> ModelResponse:
        try:
            text = self.generate_fn(request)
            return ModelResponse(
                ok=True,
                text=text,
                metadata={
                    'adapter': 'runtime-direct',
                    'provider': request.provider,
                    'model_name': request.model_name,
                },
            )
        except Exception as exc:
            return ModelResponse(
                ok=False,
                text=f'[Model adapter error] {exc}',
                metadata={'adapter': 'runtime-direct', 'error': str(exc)},
            )
class _DirectRetrievalAdapter(BaseRetrievalAdapter):
    def __init__(self, retrieve_fn) -> None:
        self.retrieve_fn = retrieve_fn
    def retrieve(self, request: RetrievalRequest) -> RetrievalResponse:
        try:
            return self.retrieve_fn(request)
        except Exception as exc:
            return RetrievalResponse(
                ok=False,
                retrieval_text='',
                chunks=[],
                metadata={'adapter': 'runtime-direct', 'error': str(exc)},
            )
class RuntimeService:
    """Factory-native runtime used by the FastAPI app."""
    def __init__(
        self,
        *,
        config_manager: ConfigManager,
        intent_router: IntentRouter,
        prompt_builder: PromptBuilder,
        project_root: str | Path | None = None,
    ) -> None:
        self.config_manager = config_manager
        self.intent_router = intent_router
        self.prompt_builder = prompt_builder
        self.project_root = Path(project_root or Path(__file__).resolve().parent.parent)
        config_root = self.project_root / 'config'
        self.session_registry = SessionRegistry()
        self.participant_registry = ParticipantRegistry()
        self.transcript_service = TranscriptService()
        self.participant_service = ParticipantService(self.participant_registry)
        self.role_service = RoleService()
        self.session_service = SessionService(
            session_registry=self.session_registry,
            participant_registry=self.participant_registry,
            transcript_service=self.transcript_service,
        )
        self.command_parser = CommandParser()
        self.event_emitter = EventEmitter()
        self.runtime_config = _RuntimeConfigBridge(config_root=config_root)
        self.identity_catalog = _RuntimeIdentityCatalog(config_manager=config_manager)
        self.identity_service = self.identity_catalog
        self.policy_service = PolicyService(self.runtime_config)
        self.tool_service = ToolService(
            config_loader=self.runtime_config,
            policy_service=self.policy_service,
            session_service=self.session_service,
            transcript_service=self.transcript_service,
        )
        self.retrieval_service = RetrievalService(
            session_service=self.session_service,
            policy_service=self.policy_service,
            system_policy_ids=['system_default'],
        )
        self.model_adapter_service = ModelAdapterService()
        self.tool_service.register_handler('files_tool', self.files_tool_handler)
        self.retrieval_service.register_adapter(HttpIndexerRetrievalAdapter(default_indexer_url=DEFAULT_INDEXER_URL))
        self.model_adapter_service.register_adapter('runtime-direct', _DirectModelAdapter(self.generate_model_response))
        self.ai_runtime_service = AIRuntimeService(
            session_service=self.session_service,
            transcript_service=self.transcript_service,
            identity_resolver=self.identity_catalog,
            policy_service=self.policy_service,
            prompt_builder=self.prompt_builder,
            model_adapter_service=self.model_adapter_service,
            retrieval_service=self.retrieval_service,
            event_emitter=self.event_emitter,
            system_policy_ids=['system_default'],
        )
        self.command_service = CommandService(
            parser=self.command_parser,
            session_service=self.session_service,
            participant_service=self.participant_service,
            role_service=self.role_service,
            transcript_service=self.transcript_service,
            identity_service=self.identity_catalog,
            tool_service=self.tool_service,
        )
        self.session_idle_ttl_sec = SESSION_IDLE_TTL_SEC
        self.max_sessions = MAX_SESSIONS
    def reload(self) -> None:
        self.config_manager.reload()
        self.intent_router.reload()
        self.identity_catalog.reload()
        self.policy_service.reload()
        self.tool_service.reload()
    def files_tool_handler(self, tool_id, participant, identity, session, args):
        try:
            response = requests.get(
                session.indexer_url.rstrip('/') + '/documents',
                params={'limit': max(1, min(int((args or {}).get('limit', 25) or 25), 100))},
                timeout=10,
            )
            response.raise_for_status()
            data = response.json()
            docs = data.get('documents') or []
            if not docs:
                content = 'No indexed documents found.'
            else:
                lines = []
                for item in docs[:25]:
                    name = item.get('name') or item.get('title') or item.get('path') or '(unknown)'
                    path = item.get('path') or ''
                    chunks = item.get('chunks')
                    extra = []
                    if chunks is not None:
                        extra.append(f'chunks={chunks}')
                    if path:
                        extra.append(path)
                    suffix = f" ({'; '.join(extra)})" if extra else ''
                    lines.append(f'- {name}{suffix}')
                content = 'Indexed documents:\n' + '\n'.join(lines)
            return ToolResult(ok=True, content=content, metadata={'tool_id': tool_id, 'source': 'indexer'})
        except Exception as exc:
            return ToolResult(ok=False, content=f'Could not reach document indexer: {exc}', metadata={'tool_id': tool_id, 'error': str(exc)})

    def generate_model_response(self, request: ModelRequest) -> str:
        messages = [
            {'role': 'system', 'content': request.system_text},
            {'role': 'user', 'content': request.user_text},
        ]
        response = requests.post(
            DEFAULT_OLLAMA_URL.rstrip('/') + '/api/chat',
            json={
                'model': request.model_name or DEFAULT_MODEL,
                'stream': False,
                'keep_alive': '15m',
                'messages': messages,
                'options': {'temperature': 0.2, 'num_predict': 480},
            },
            timeout=REQUEST_TIMEOUT_SEC,
        )
        response.raise_for_status()
        data = response.json() if response.content else {}
        text = _extract_model_text(data)
        if text:
            return text
        raise ValueError(f"Model returned no text payload. Keys: {sorted(data.keys())}")
    def get_or_create_session(self, session_id: str | None, *, assistant_name: str | None = None, indexer_url: str | None = None, metadata: dict | None = None):
        self.prune_sessions()
        sid = session_id or str(uuid.uuid4())
        existing = self.session_service.get_session(sid)
        if existing is None:
            self.enforce_max_sessions()
        return self.session_service.get_or_create_session(
            sid,
            assistant_name=assistant_name or self.config_manager.get_assistant_name() or DEFAULT_ASSISTANT_NAME,
            indexer_url=indexer_url or DEFAULT_INDEXER_URL,
            metadata=metadata or {},
        )
    def get_or_create_human(self, session_id: str, *, identity_id: str = 'human_default', metadata: dict | None = None):
        session = self.get_or_create_session(session_id)
        existing = next((p for p in self.participant_service.list_session_participants(session_id) if p.participant_type == ParticipantType.HUMAN and p.identity_id == identity_id), None)
        if existing is not None:
            if metadata:
                merged = dict(existing.metadata)
                merged.update(metadata)
                existing.metadata = merged
            return existing
        role = self.session_service.assign_first_human_host_if_needed(session, ParticipantType.HUMAN, None)
        participant = self.participant_service.create_participant(
            identity_id=identity_id,
            participant_type=ParticipantType.HUMAN,
            session_id=session_id,
            role=role,
            metadata=metadata or {},
        )
        self.session_service.join_session(session, participant)
        return participant
    def get_or_create_ai(self, session_id: str, *, identity_id: str = 'aster_default'):
        session = self.get_or_create_session(session_id)
        existing = next((p for p in self.participant_service.list_session_participants(session_id) if p.participant_type == ParticipantType.AI and p.identity_id == identity_id), None)
        if existing is not None:
            return existing
        participant = self.participant_service.create_participant(
            identity_id=identity_id,
            participant_type=ParticipantType.AI,
            session_id=session_id,
            role=SessionRole.HOST,
        )
        self.session_service.join_session(session, participant)
        return participant
    def session_has_bootstrap_greeting(self, session_id: str) -> bool:
        session = self.session_service.get_session(session_id)
        if session is None:
            return False
        return any(
            entry.entry_type.value == 'ai' and entry.metadata.get('bootstrap_kind') == 'greeting'
            for entry in session.transcript
        )

    def build_bootstrap_greeting(self, session_id: str, ai_participant_id: str) -> str:
        session = self.get_or_create_session(session_id)
        return (
            f"Hi, I'm {session.assistant_name}. "
            'I am your local system-agent assistant. I can chat, help with files and retrieval, and coordinate the Helios runtime for this session.'
        )

    def bootstrap_session(
        self,
        session_id: str | None,
        *,
        assistant_name: str | None = None,
        indexer_url: str | None = None,
        metadata: dict | None = None,
        human_identity_id: str = 'human_default',
        ai_identity_id: str = 'aster_default',
    ) -> dict[str, Any]:
        session = self.get_or_create_session(
            session_id,
            assistant_name=assistant_name,
            indexer_url=indexer_url,
            metadata=metadata,
        )
        human = self.get_or_create_human(session.session_id, identity_id=human_identity_id, metadata=metadata)
        ai = self.get_or_create_ai(session.session_id, identity_id=ai_identity_id)

        initial_messages: list[dict[str, Any]] = []
        if not self.session_has_bootstrap_greeting(session.session_id):
            greeting = self.build_bootstrap_greeting(session.session_id, ai.participant_id)
            entry = self.transcript_service.append_ai_message(session, ai.participant_id, greeting)
            entry.metadata.update({'bootstrap_kind': 'greeting', 'source': 'session_bootstrap'})
            initial_messages.append({
                'entry_id': entry.entry_id,
                'participant_id': ai.participant_id,
                'role': 'assistant',
                'content': entry.content,
                'bootstrap_kind': 'greeting',
            })
            session.metadata['greeting_sent'] = True
        else:
            session.metadata.setdefault('greeting_sent', True)

        session.metadata['bootstrap_complete'] = True
        session.touch()
        return {
            'session': session,
            'human': human,
            'ai': ai,
            'initial_messages': initial_messages,
        }

    def _remove_session(self, session_id: str, reason: str) -> bool:
        session = self.session_service.get_session(session_id)
        if session is None:
            return False
        for participant in list(self.participant_service.list_session_participants(session_id)):
            self.participant_service.remove_participant(participant.participant_id)
        self.session_registry.delete(session_id)
        return True

    def cleanup_expired_sessions(self, *, now: datetime | None = None) -> dict[str, int]:
        now = now or datetime.now(UTC)
        ttl = max(0, int(self.session_idle_ttl_sec))
        if ttl <= 0:
            return {'expired_removed': 0}
        cutoff = now - timedelta(seconds=ttl)
        expired_ids = [
            session.session_id
            for session in self.session_registry.list_active()
            if session.updated_at <= cutoff
        ]
        removed = 0
        for session_id in expired_ids:
            if self._remove_session(session_id, 'Session expired due to inactivity.'):
                removed += 1
        return {'expired_removed': removed}

    def enforce_max_sessions(self) -> dict[str, int]:
        max_sessions = max(1, int(self.max_sessions))
        sessions = sorted(
            self.session_registry.list_active(),
            key=lambda session: session.updated_at,
        )
        overflow = max(0, len(sessions) - max_sessions + 1)
        removed = 0
        for session in sessions[:overflow]:
            if self._remove_session(session.session_id, 'Session evicted due to capacity limit.'):
                removed += 1
        return {'capacity_removed': removed}

    def prune_sessions(self, *, now: datetime | None = None) -> dict[str, int]:
        result = self.cleanup_expired_sessions(now=now)
        result.update(self.enforce_max_sessions())
        return result

    def flush(self, session_id: str | None = None) -> dict:
        if session_id:
            removed = self._remove_session(session_id, 'Session flushed by user request.')
            return {'ok': True, 'session_id': session_id, 'removed': removed}
        for sid in [s.session_id for s in self.session_registry.list_active()]:
            self.flush(sid)
        return {'ok': True, 'session_count': 0}
