from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from aster.engine.models.identity import AIIdentity
from aster.engine.models.model_io import ModelRequest
from aster.engine.models.participant import Participant
from aster.engine.runtime.event_emitter import EventEmitter
from aster.engine.services.model_adapter_service import ModelAdapterService
from aster.engine.services.policy_service import PolicyService
from aster.engine.services.retrieval_service import RetrievalService
from aster.engine.services.session_service import SessionService
from aster.engine.services.transcript_service import TranscriptService


@dataclass(slots=True)
class AIRuntimeResult:
    ok: bool
    response_text: str
    metadata: dict | None = None


class AIRuntimeService:
    def __init__(
        self,
        session_service: SessionService,
        transcript_service: TranscriptService,
        identity_resolver,
        policy_service: PolicyService,
        prompt_builder,
        model_adapter_service: ModelAdapterService,
        retrieval_service: RetrievalService,
        event_emitter: EventEmitter,
        system_policy_ids: list[str] | None = None,
    ) -> None:
        self.session_service = session_service
        self.transcript_service = transcript_service
        self.identity_resolver = identity_resolver
        self.policy_service = policy_service
        self.prompt_builder = prompt_builder
        self.model_adapter_service = model_adapter_service
        self.retrieval_service = retrieval_service
        self.event_emitter = event_emitter
        self.system_policy_ids = system_policy_ids or []

    def _load_ai_identity(self, ai_actor: Participant) -> AIIdentity:
        return self.identity_resolver.get_ai_identity(ai_actor.identity_id)

    def _assemble_instruction_text(self, ai_identity: AIIdentity) -> str:
        layers = self.identity_resolver.get_instruction_layers(ai_identity.instruction_layer_refs)
        return '\n\n'.join(layer.content for layer in layers if layer.enabled)

    def _assemble_context_text(self, ai_identity: AIIdentity) -> str:
        layers = self.identity_resolver.get_context_layers(ai_identity.context_layer_refs)
        return '\n\n'.join((layer.content or '') for layer in layers if layer.enabled and (layer.content or '').strip())

    def build_model_request(
        self,
        human_actor: Participant,
        ai_actor: Participant,
        latest_user_message: str,
        retrieval_text: str | None = None,
        system_context: dict | None = None,
        intent: str = 'general',
    ) -> tuple[ModelRequest, dict]:
        session = self.session_service.get_session(human_actor.session_id)
        if session is None:
            raise ValueError('No active session.')

        ai_identity = self._load_ai_identity(ai_actor)
        model_def = self.identity_resolver.get_model(ai_identity.model_ref)
        instruction_text = self._assemble_instruction_text(ai_identity)
        context_text = self._assemble_context_text(ai_identity)
        transcript_text = self.transcript_service.build_plaintext_context(session)
        effective_policy = self.policy_service.resolve(
            system_policy_ids=self.system_policy_ids,
            session=session,
            identity=ai_identity,
        )
        prompt = self.prompt_builder.build_packet(
            assistant_name=session.assistant_name,
            latest_user_message=latest_user_message,
            transcript_text=transcript_text,
            retrieval_text=retrieval_text,
            instruction_text=instruction_text,
            context_text=context_text,
            system_context=system_context,
            intent=intent,
            policy_rules=effective_policy.rules,
        )
        request = ModelRequest(
            session_id=session.session_id,
            model_id=model_def.model_id,
            provider=model_def.provider,
            model_name=model_def.model_name,
            system_text=prompt.system_text,
            user_text=prompt.user_text,
            metadata={
                'human_participant_id': human_actor.participant_id,
                'ai_participant_id': ai_actor.participant_id,
                'ai_identity_id': ai_identity.identity_id,
                'policy_sources': effective_policy.sources,
                'system_context_present': bool(system_context),
            },
        )
        debug = {
            'ai_identity': ai_identity,
            'model_def': model_def,
            'effective_policy': effective_policy,
            'prompt': {'system_text': prompt.system_text, 'user_text': prompt.user_text},
        }
        return request, debug

    def generate_for_session(
        self,
        human_actor: Participant,
        ai_actor: Participant,
        latest_user_message: str,
        retrieval_text: str | None = None,
        system_context: dict | None = None,
        intent: str = 'general',
    ) -> AIRuntimeResult:
        session = self.session_service.get_session(human_actor.session_id)
        if session is None:
            return AIRuntimeResult(ok=False, response_text='No active session.')
        try:
            ai_identity = self._load_ai_identity(ai_actor)
            retrieval_response = None
            if retrieval_text is None:
                retrieval_response = self.retrieval_service.retrieve(
                    participant=human_actor,
                    identity=ai_identity,
                    query_text=latest_user_message,
                    use_rag=True,
                    max_chunks=5,
                    metadata={'requested_by': 'ai_runtime', 'ai_identity_id': ai_identity.identity_id},
                )
                retrieval_text = ''
                if retrieval_response.ok and retrieval_response.retrieval_text.strip():
                    retrieval_text = retrieval_response.retrieval_text
            else:
                retrieval_text = retrieval_text or ''
            request, debug = self.build_model_request(
                human_actor=human_actor,
                ai_actor=ai_actor,
                latest_user_message=latest_user_message,
                retrieval_text=retrieval_text,
                system_context=system_context,
                intent=intent,
            )
            model_def = debug['model_def']
        except Exception as exc:
            return AIRuntimeResult(
                ok=False,
                response_text=f'[AI runtime request build error] {exc}',
                metadata={'error': str(exc)},
            )
        response = self.model_adapter_service.generate(model_def, request)
        if not response.ok:
            return AIRuntimeResult(ok=False, response_text=response.text, metadata=response.metadata)
        self.transcript_service.append_ai_message(
            session=session,
            participant_id=ai_actor.participant_id,
            content=response.text,
        )
        return AIRuntimeResult(
            ok=True,
            response_text=response.text,
            metadata={
                **response.metadata,
                'retrieval': retrieval_response.metadata if retrieval_response else {},
            },
        )

    def stream_for_session(
        self,
        human_actor: Participant,
        ai_actor: Participant,
        latest_user_message: str,
        retrieval_text: str | None = None,
        system_context: dict | None = None,
        intent: str = 'general',
    ) -> Iterator[str]:
        session = self.session_service.get_session(human_actor.session_id)
        if session is None:
            yield self.event_emitter.error('No active session.')
            yield self.event_emitter.done({'ok': False})
            return
        yield self.event_emitter.event(
            'routing',
            {
                'session_id': session.session_id,
                'human_participant_id': human_actor.participant_id,
                'ai_participant_id': ai_actor.participant_id,
            },
        )
        yield self.event_emitter.event('retrieval', {'session_id': session.session_id, 'query': latest_user_message})
        result = self.generate_for_session(
            human_actor=human_actor,
            ai_actor=ai_actor,
            latest_user_message=latest_user_message,
            retrieval_text=retrieval_text,
            system_context=system_context,
            intent=intent,
        )
        if not result.ok:
            yield self.event_emitter.error(result.response_text)
            yield self.event_emitter.done({'ok': False, 'metadata': result.metadata or {}})
            return
        for chunk in self.event_emitter.chunk_stream(result.response_text):
            yield chunk
        yield self.event_emitter.done({'ok': True, 'metadata': result.metadata or {}})
