from __future__ import annotations

from aster.intent import IntentType, classify_intent


def test_general_knowledge_question_bypasses_rag():
    result = classify_intent('How does nuclear fission work?')
    assert result.primary_intent == IntentType.GENERAL
    assert result.use_rag is False
    assert result.require_grounding is False


def test_document_question_requires_grounding():
    result = classify_intent('What do my documents say about project architecture?')
    assert result.primary_intent == IntentType.DOCUMENT
    assert result.use_rag is True
    assert result.require_grounding is True
    assert result.allow_general_fallback is False


def test_document_listing_detected_without_rag():
    result = classify_intent('What files are indexed right now?')
    assert result.primary_intent == IntentType.DOCUMENT_LIST
    assert result.use_rag is False
    assert result.retrieval_mode == 'document-list'


def test_system_question_prefers_tools():
    result = classify_intent('What CPU do I have?')
    assert result.primary_intent == IntentType.SYSTEM
    assert result.use_tools is True
    assert result.use_rag is False
