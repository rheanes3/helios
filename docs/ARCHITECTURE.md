# Helios Architecture

Helios is a local-first AI system built on three components:

Client → Agent → Indexer

## Principles
- Clear separation of concerns
- Agent is the orchestrator
- Indexer is retrieval-only
- Client is UI-only

## Flow
User → Client → Agent → (Indexer) → Model → Agent → Client
