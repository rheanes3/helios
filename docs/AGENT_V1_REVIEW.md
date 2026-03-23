# Agent v1 Review

## Purpose
Core orchestration engine of Helios.

## Responsibilities
- Session management
- Prompt construction
- Routing (chat, RAG, tools)
- Model interaction
- Streaming responses

## Boundaries
- Only component that talks to model and indexer

## v1 Certification
- Stable routing
- Deterministic prompt assembly
- Handles failures gracefully

## Future
- Multi-agent support
- Tool ecosystem
