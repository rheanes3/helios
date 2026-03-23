from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import requests
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse

from config_manager import ConfigManager

from .chat_stream_runtime import stream_chat
from .intent_router import IntentRouter
from .models import ChatRequest, ConnectRequest, FlushRequest
from .prompt_builder import PromptBuilder
from .routing import sanitize_text
from .runtime_service import RuntimeService
from .settings import DEFAULT_ASSISTANT_NAME, DEFAULT_MODEL, DEFAULT_OLLAMA_URL, SESSION_CLEANUP_INTERVAL_SEC
from . import APP_TITLE, APP_VERSION


def _warm_provider() -> dict:
    try:
        response = requests.post(
            DEFAULT_OLLAMA_URL.rstrip('/') + '/api/chat',
            json={
                'model': DEFAULT_MODEL,
                'stream': False,
                'keep_alive': '15m',
                'messages': [
                    {'role': 'system', 'content': f'You are {DEFAULT_ASSISTANT_NAME}. Reply READY.'},
                    {'role': 'user', 'content': 'wake'},
                ],
                'options': {'temperature': 0, 'num_predict': 8},
            },
            timeout=60,
        )
        response.raise_for_status()
        return {'wake_completed': True, 'wake_error': None}
    except Exception as exc:
        return {'wake_completed': False, 'wake_error': str(exc)}


def create_app() -> FastAPI:
    project_root = Path(__file__).resolve().parent.parent
    config_manager = ConfigManager(project_root)
    config_manager.load()
    intent_router = IntentRouter(config_manager)
    prompt_builder = PromptBuilder(config_manager)
    runtime = RuntimeService(
        config_manager=config_manager,
        intent_router=intent_router,
        prompt_builder=prompt_builder,
        project_root=project_root,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.warm_status = _warm_provider()

        async def _session_cleanup_loop() -> None:
            interval = max(1, int(SESSION_CLEANUP_INTERVAL_SEC))
            while True:
                runtime.prune_sessions()
                await asyncio.sleep(interval)

        cleanup_task = asyncio.create_task(_session_cleanup_loop())
        app.state.session_cleanup_task = cleanup_task
        try:
            yield
        finally:
            cleanup_task.cancel()
            with suppress(asyncio.CancelledError):
                await cleanup_task

    app = FastAPI(
        title=APP_TITLE,
        version=APP_VERSION,
        lifespan=lifespan,
    )
    app.state.runtime = runtime
    app.state.warm_status = {'wake_completed': False, 'wake_error': None}

    @app.get('/health')
    def health() -> dict:
        runtime = app.state.runtime
        return {
            'ok': True,
            'role': 'system-agent',
            'assistant_name': runtime.config_manager.get_assistant_name(),
            'ollama_url': DEFAULT_OLLAMA_URL,
            'model': DEFAULT_MODEL,
            'active_sessions': len(runtime.session_registry.list_active()),
            'active_participants': len(list(runtime.participant_registry.values())),
            'factory_runtime': True,
            'session_idle_ttl_sec': runtime.session_idle_ttl_sec,
            'session_cleanup_interval_sec': SESSION_CLEANUP_INTERVAL_SEC,
            **app.state.warm_status,
        }

    @app.post('/assistant/connect')
    def connect(req: ConnectRequest | None = None) -> dict:
        req = req or ConnectRequest()
        runtime = app.state.runtime
        bootstrap = runtime.bootstrap_session(
            req.session_id,
            assistant_name=req.assistant_name,
            indexer_url=req.indexer_url,
            metadata={'client_version': req.client_version} if req.client_version else {},
        )
        session = bootstrap['session']
        human = bootstrap['human']
        ai = bootstrap['ai']
        initial_messages = bootstrap['initial_messages']
        intro = initial_messages[0]['content'] if initial_messages else ''
        return {
            'ok': True,
            'assistant_name': session.assistant_name,
            'intro': intro,
            'initial_messages': initial_messages,
            'session_id': session.session_id,
            'indexer_url': session.indexer_url,
            'participant_id': human.participant_id,
            'role': human.role.value,
            'assistant_participant_id': ai.participant_id,
            'assistant_role': ai.role.value,
            'greeting_emitted': bool(initial_messages),
        }

    @app.post('/chat_stream')
    def chat_stream(req: ChatRequest):
        if not sanitize_text(req.message):
            raise HTTPException(status_code=400, detail='message is empty')
        return StreamingResponse(
            stream_chat(req, app.state.runtime),
            media_type='text/event-stream',
            headers={
                'Cache-Control': 'no-cache, no-transform',
                'Connection': 'keep-alive',
                'X-Accel-Buffering': 'no',
            },
        )

    @app.post('/state/flush')
    def state_flush(req: FlushRequest | None = None) -> dict:
        req = req or FlushRequest()
        return app.state.runtime.flush(req.session_id)

    @app.post('/admin/reload-config')
    def reload_config() -> dict:
        app.state.runtime.reload()
        return {'ok': True}

    return app
