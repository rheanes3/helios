from __future__ import annotations

from aster.engine.models.events import SystemEvent
from aster.engine.models.session import Session
from aster.engine.models.transcript import TranscriptEntry, TranscriptEntryType


class TranscriptService:
    def append_human_message(self, session: Session, participant_id: str, content: str) -> TranscriptEntry:
        entry = TranscriptEntry(session_id=session.session_id, participant_id=participant_id, entry_type=TranscriptEntryType.HUMAN, content=content)
        session.transcript.append(entry)
        session.touch()
        return entry

    def append_ai_message(self, session: Session, participant_id: str, content: str) -> TranscriptEntry:
        entry = TranscriptEntry(session_id=session.session_id, participant_id=participant_id, entry_type=TranscriptEntryType.AI, content=content)
        session.transcript.append(entry)
        session.touch()
        return entry

    def append_system_event(self, session: Session, event: SystemEvent) -> TranscriptEntry:
        entry = TranscriptEntry(session_id=session.session_id, participant_id=None, entry_type=TranscriptEntryType.SYSTEM_EVENT, content=event.message, metadata={'event_type': event.event_type.value, **event.metadata})
        session.transcript.append(entry)
        session.touch()
        return entry

    def append_tool_entry(self, session: Session, participant_id: str | None, content: str, metadata: dict | None = None) -> TranscriptEntry:
        entry = TranscriptEntry(session_id=session.session_id, participant_id=participant_id, entry_type=TranscriptEntryType.TOOL, content=content, metadata=metadata or {})
        session.transcript.append(entry)
        session.touch()
        return entry

    def get_transcript(self, session: Session) -> list[TranscriptEntry]:
        return session.transcript

    def build_plaintext_context(self, session: Session, max_entries: int = 20) -> str:
        """Build a minimal conversational context for the LLM.

        Excludes system lifecycle chatter to avoid prompt leakage such as
        "System: ... joined session" appearing in model output.
        Also avoids including tool traces by default because they tend to
        distract the model from the current user question.
        """
        recent = session.transcript[-max_entries:]
        lines: list[str] = []
        for entry in recent:
            if entry.entry_type == TranscriptEntryType.HUMAN:
                lines.append(f'User: {entry.content}')
            elif entry.entry_type == TranscriptEntryType.AI:
                lines.append(f'Assistant: {entry.content}')
        return '\n'.join(lines)
