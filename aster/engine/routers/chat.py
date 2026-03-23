from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from aster.engine.models.participant import ParticipantType, SessionRole
from aster.engine.services.ai_runtime_service import AIRuntimeService
from aster.engine.services.command_service import CommandService
from aster.engine.services.participant_service import ParticipantService
from aster.engine.services.session_service import SessionService
from aster.engine.services.transcript_service import TranscriptService


class ChatRequest(BaseModel):
    session_id: str
    message: str
    participant_id: str | None = None
    identity_id: str = 'human_default'
    metadata: dict[str, Any] = Field(default_factory=dict)


class ChatResponse(BaseModel):
    ok: bool
    session_id: str
    participant_id: str | None = None
    role: str | None = None
    response: str
    transcript_size: int = 0

def should_use_rag(message: str) -> bool:
    m = message.lower().strip()

    chat_only = [
        "hello", "hi", "hey",
        "how are you",
        "good morning", "good afternoon", "good evening",
        "thanks", "thank you",
        "ok", "okay"
    ]

    for phrase in chat_only:
        if m.startswith(phrase):
            return False

    doc_keywords = [
        "document", "docs",
        "file", "files",
        "notes",
        "index",
        "search",
        "what does",
        "summarize",
        "explain"
    ]

    for keyword in doc_keywords:
        if keyword in m:
            return True

    return False

def build_chat_router(session_service: SessionService, participant_service: ParticipantService, transcript_service: TranscriptService, command_service: CommandService, ai_runtime_service: AIRuntimeService) -> APIRouter:
    router = APIRouter()

    def get_or_create_human_participant(req: ChatRequest):
        if req.participant_id:
            existing = participant_service.get_participant(req.participant_id)
            if existing is not None:
                if existing.session_id != req.session_id:
                    session_service.switch_session(existing, req.session_id)
                return existing
        session = session_service.get_or_create_session(req.session_id)
        role = session_service.assign_first_human_host_if_needed(session=session, participant_type=ParticipantType.HUMAN, current_role=None)
        participant = participant_service.create_participant(identity_id=req.identity_id, participant_type=ParticipantType.HUMAN, session_id=req.session_id, role=role, metadata=req.metadata)
        session_service.join_session(session, participant)
        return participant

    def get_or_create_default_ai_participant(session_id: str):
        session = session_service.get_or_create_session(session_id)
        participants = participant_service.list_session_participants(session_id)
        for p in participants:
            if p.participant_type == ParticipantType.AI and p.identity_id == 'aster_default':
                return p
        ai_participant = participant_service.create_participant(identity_id='aster_default', participant_type=ParticipantType.AI, session_id=session_id, role=SessionRole.USER)
        session_service.join_session(session, ai_participant)
        return ai_participant

    @router.post('/chat', response_model=ChatResponse)
    def chat(req: ChatRequest):
        session_service.get_or_create_session(req.session_id)
        human_actor = get_or_create_human_participant(req)
        session = session_service.get_session(human_actor.session_id)
        if command_service.is_command(req.message):
            cmd = command_service.parse(req.message)
            result = command_service.execute(human_actor, cmd)
            session = session_service.get_session(human_actor.session_id)
            transcript_size = len(session.transcript) if session else 0
            return ChatResponse(ok=result.ok, session_id=human_actor.session_id, participant_id=human_actor.participant_id, role=human_actor.role.value, response=result.message, transcript_size=transcript_size)
        transcript_service.append_human_message(session=session, participant_id=human_actor.participant_id, content=req.message)
        ai_actor = get_or_create_default_ai_participant(human_actor.session_id)
        use_rag = should_use_rag(req.message)        
        ai_result = ai_runtime_service.generate_for_session(human_actor=human_actor, ai_actor=ai_actor, latest_user_message=req.message)        
        session = session_service.get_session(human_actor.session_id)        
        return ChatResponse(ok=ai_result.ok, session_id=human_actor.session_id, participant_id=human_actor.participant_id, role=human_actor.role.value, response=ai_result.response_text, transcript_size=len(session.transcript) if session else 0)

    @router.post('/chat_stream')
    def chat_stream(req: ChatRequest):
        session_service.get_or_create_session(req.session_id)
        human_actor = get_or_create_human_participant(req)
        session = session_service.get_session(human_actor.session_id)
        if command_service.is_command(req.message):
            cmd = command_service.parse(req.message)
            result = command_service.execute(human_actor, cmd)
            def command_stream():
                yield ai_runtime_service.event_emitter.message(result.message)
                yield ai_runtime_service.event_emitter.done({'ok': result.ok})
            return StreamingResponse(command_stream(), media_type='text/event-stream')
        transcript_service.append_human_message(session=session, participant_id=human_actor.participant_id, content=req.message)
        ai_actor = get_or_create_default_ai_participant(human_actor.session_id)
        use_rag = should_use_rag(req.message)
        return StreamingResponse(ai_runtime_service.stream_for_session(human_actor=human_actor, ai_actor=ai_actor, latest_user_message=req.message), media_type='text/event-stream')

    return router
