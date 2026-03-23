from pathlib import Path
from aster.engine.models.events import SystemEvent, SystemEventType
from aster.engine.models.session import Session, SessionState
from aster.engine.services.transcript_service import TranscriptService
from aster.prompt_builder import PromptBuilder
from config_manager import ConfigManager


def test_transcript_context_omits_system_and_tool_entries():
    session = Session(session_id="s1", state=SessionState.ACTIVE)
    svc = TranscriptService()
    svc.append_system_event(
        session,
        SystemEvent(event_type=SystemEventType.SESSION_CREATED, message="assistant joined"),
    )
    svc.append_human_message(session, "u1", "What do my documents say?")
    svc.append_ai_message(session, "a1", "Earlier answer")
    svc.append_tool_entry(session, None, "tool trace here")

    text = svc.build_plaintext_context(session)

    assert "System:" not in text
    assert "Tool:" not in text
    assert "assistant joined" not in text
    assert "User: What do my documents say?" in text
    assert "Assistant: Earlier answer" in text


def test_prompt_builder_adds_rag_grounding():
    project_root = Path(__file__).resolve().parents[1]
    config = ConfigManager(root=project_root / "config")
    builder = PromptBuilder(config_manager=config)

    packet = builder.build_packet(
        assistant_name="Aster",
        latest_user_message="What do my documents say about project architecture?",
        transcript_text="",
        retrieval_text="Document chunk about architecture.",
        instruction_text="",
        context_text="",
        intent="document_question",
        policy_rules=None,
    )

    assert "Document chunk about architecture." in packet.system_text
    assert "RETRIEVED CONTEXT" in packet.system_text
    assert "Current intent: document_question." in packet.system_text
    assert "Question:" in packet.user_text
    assert "What do my documents say about project architecture?" in packet.user_text
