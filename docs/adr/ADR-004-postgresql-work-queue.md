# ADR-004: PostgreSQL SKIP LOCKED Work Queue vs. Redis/Celery Infrastructure

## Status
Accepted

## Context
FIDP requires background task execution for document ingestion, OCR, and multi-sheet exports. Introducing Redis and Celery or RabbitMQ increases container complexity, operational overhead, and backup coordination challenges.

## Decision
We implement a queue directly in PostgreSQL using `SELECT ... FOR UPDATE SKIP LOCKED` (`fidp_api.db.queue`):
- Atomic task claims with worker heartbeat tracking.
- Exponential backoff retry policies.
- Background reaper reclaiming stale abandoned jobs.

## Consequences
- **Positive:** Zero extra infrastructure containers; single backup restores operational data and queued jobs.
- **Positive:** Strict transactional consistency with document and result tables.
- **Negative:** Not designed for $> 100,000$ messages/second (FIDP typical throughput is $10-500$ documents/minute).