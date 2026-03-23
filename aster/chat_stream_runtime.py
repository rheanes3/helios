from __future__ import annotations

import queue
import threading
import time

from .models import ChatRequest
from .runtime_service import RuntimeService
from .routing import extract_system_context, normalize_message, sanitize_text
from .streaming import comment, event


def stream_chat(req: ChatRequest, runtime: RuntimeService):
    started = time.time()

    try:
        effective_system_context = extract_system_context(req.system_context, req.metadata)
        session = runtime.get_or_create_session(
            req.session_id,
            assistant_name=req.assistant_name,
            indexer_url=req.indexer_url,
            metadata=req.metadata,
        )
        human_actor = runtime.get_or_create_human(
            session.session_id,
            metadata={
                'client_metadata': req.metadata or {},
                'system_context_present': bool(effective_system_context),
            },
        )
        normalized_message = normalize_message(req.message)

        route = runtime.intent_router.route(
            normalized_message,
            use_rag=req.use_rag,
            system_context=effective_system_context,
        )

        routing = {
            'session_id': session.session_id,
            'assistant_name': session.assistant_name,
            'participant_id': human_actor.participant_id,
            'role': human_actor.role.value,
            'use_rag': bool(req.use_rag),
            'indexer_ok': False,
            'planner_used': False,
            'phase': 'runtime',
            'intent': route.intent,
            'routing_confidence': route.confidence,
            'routing_reasons': route.reasons or [],
            'use_system': route.use_system,
            'system_context_present': bool(effective_system_context),
        }
        rag_payload = {
            'timing_ms': 0,
            'retrieval_mode': None,
            'citations': [],
            'direct_context_hit': False,
            'error': None,
        }

        if runtime.command_service.is_command(normalized_message):
            cmd = runtime.command_service.parse(normalized_message)
            result = runtime.command_service.execute(human_actor, cmd)
            current_session = runtime.session_service.get_session(human_actor.session_id)

            yield event('routing', routing)
            if req.debug_rag:
                yield event('rag', rag_payload)
            yield event('start', {
                'assistant_name': session.assistant_name,
                'session_id': human_actor.session_id,
            })
            yield event('delta', {'delta': result.message})
            yield event('citations', {'citations': []})
            yield event('done', {
                'ok': result.ok,
                'elapsed_ms': int((time.time() - started) * 1000),
                'session_id': human_actor.session_id,
                'transcript_size': len(current_session.transcript) if current_session else 0,
                'phase': 'runtime-command',
                'finish_reason': 'command',
            })
            return

        runtime.transcript_service.append_human_message(
            session,
            human_actor.participant_id,
            normalized_message,
        )
        ai_actor = runtime.get_or_create_ai(session.session_id)

        retrieval_text = ''
        if route.intent == 'documents_listing':
            listing = runtime.files_tool_handler('files_tool', human_actor, None, session, {'limit': 25})
            text = listing.content if listing.ok else listing.content
            yield event('routing', {**routing, 'retrieval_mode': 'document-list'})
            if req.debug_rag:
                yield event('rag', rag_payload)
            yield event('start', {
                'assistant_name': session.assistant_name,
                'session_id': session.session_id,
            })
            yield event('delta', {'delta': text})
            yield event('citations', {'citations': []})
            yield event('done', {
                'ok': listing.ok,
                'elapsed_ms': int((time.time() - started) * 1000),
                'session_id': session.session_id,
                'retrieval_mode': 'document-list',
                'phase': 'runtime',
                'finish_reason': 'documents_listing',
            })
            return

        if route.use_rag and req.use_rag:
            ai_identity = runtime.identity_service.get_ai_identity(ai_actor.identity_id)
            retrieval_response = runtime.retrieval_service.retrieve(
                participant=human_actor,
                identity=ai_identity,
                query_text=normalized_message,
                use_rag=True,
                max_chunks=5,
                metadata={'indexer_url': session.indexer_url},
            )
            if retrieval_response.ok:
                retrieval_text = retrieval_response.retrieval_text
                meta = retrieval_response.metadata or {}
                routing['indexer_ok'] = bool(meta.get('indexer_ok', retrieval_response.ok))
                routing['retrieval_mode'] = meta.get('retrieval_mode')
                rag_payload.update({
                    'timing_ms': meta.get('timing_ms', 0),
                    'retrieval_mode': meta.get('retrieval_mode'),
                    'citations': meta.get('citations', []),
                    'error': meta.get('error'),
                })
            else:
                rag_payload['error'] = (retrieval_response.metadata or {}).get('error')

            if route.intent == 'document_question' and (not sanitize_text(retrieval_text) or not rag_payload.get('citations')):
                fallback_text = 'I could not find grounded support for that in your indexed documents.'
                yield event('routing', routing)
                if req.debug_rag:
                    yield event('rag', rag_payload)
                yield event('start', {
                    'assistant_name': session.assistant_name,
                    'session_id': session.session_id,
                })
                yield event('delta', {'delta': fallback_text})
                yield event('citations', {'citations': rag_payload.get('citations', [])})
                yield event('done', {
                    'ok': True,
                    'elapsed_ms': int((time.time() - started) * 1000),
                    'session_id': session.session_id,
                    'retrieval_mode': rag_payload.get('retrieval_mode'),
                    'phase': 'runtime',
                    'finish_reason': 'grounded_no_support',
                })
                return

        yield event('routing', routing)
        if req.debug_rag:
            yield event('rag', rag_payload)
        yield event('start', {
            'assistant_name': session.assistant_name,
            'session_id': session.session_id,
        })

        result_queue: queue.Queue[tuple[str, object]] = queue.Queue(maxsize=1)

        def _run_generation() -> None:
            try:
                result = runtime.ai_runtime_service.generate_for_session(
                    human_actor=human_actor,
                    ai_actor=ai_actor,
                    latest_user_message=normalized_message,
                    retrieval_text=retrieval_text,
                    system_context=effective_system_context,
                    intent=route.intent,
                )
                result_queue.put(('result', result))
            except Exception as exc:
                result_queue.put(('exception', exc))

        worker = threading.Thread(target=_run_generation, daemon=True)
        worker.start()

        heartbeat_seconds = 10.0
        while True:
            try:
                kind, payload = result_queue.get(timeout=heartbeat_seconds)
                break
            except queue.Empty:
                yield comment('keep-alive')

        if kind == 'exception':
            raise payload

        result = payload
        if not result.ok:
            yield event('error', {'error': result.response_text})
            yield event('citations', {'citations': rag_payload.get('citations', [])})
            yield event('done', {
                'ok': False,
                'elapsed_ms': int((time.time() - started) * 1000),
                'session_id': session.session_id,
                'phase': 'runtime',
                'finish_reason': 'model_error',
            })
            return

        text = sanitize_text(result.response_text)
        if not text:
            yield event('error', {'error': 'Model returned no content.'})
            yield event('citations', {'citations': rag_payload.get('citations', [])})
            yield event('done', {
                'ok': False,
                'elapsed_ms': int((time.time() - started) * 1000),
                'session_id': session.session_id,
                'phase': 'runtime',
                'finish_reason': 'empty_response',
            })
            return

        chunk_size = 160
        for i in range(0, len(text), chunk_size):
            yield event('delta', {'delta': text[i:i + chunk_size]})

        current_session = runtime.session_service.get_session(session.session_id)
        yield event('citations', {'citations': rag_payload.get('citations', [])})
        yield event('done', {
            'ok': True,
            'elapsed_ms': int((time.time() - started) * 1000),
            'session_id': session.session_id,
            'transcript_size': len(current_session.transcript) if current_session else 0,
            'retrieval_mode': rag_payload.get('retrieval_mode'),
            'phase': 'runtime',
            'finish_reason': 'stop',
        })

    except Exception as exc:
        yield event('error', {'error': str(exc)})
        yield event('done', {
            'ok': False,
            'elapsed_ms': int((time.time() - started) * 1000),
            'phase': 'runtime-exception',
            'finish_reason': 'exception',
        })
