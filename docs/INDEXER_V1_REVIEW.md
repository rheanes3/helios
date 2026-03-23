# Indexer v1 Review

## Purpose
Provides document retrieval for the system agent.

## Responsibilities
- Ingest documents
- Chunk content
- Generate embeddings
- Retrieve relevant results

## Boundaries
- Does not generate responses
- Does not manage sessions
- Not aware of UI

## v1 Certification
- Separate service
- Stable API
- Graceful failure when unavailable

## Future
- Incremental indexing
- Background watchers
