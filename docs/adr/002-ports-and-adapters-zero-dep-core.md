# ADR-002: Ports-and-Adapters Architecture with Zero-Dependency Core

- **Status:** Accepted
- **Date:** 2026-12-27

## Context
As a Forward Deployed Engineer (FDE) running client POCs, heavy dependency downloads, external API keys, and cloud DB provisioning often block end-to-end validation. At the same time, the codebase must mirror production enterprise architecture so cloud swaps do not require rewriting business logic.

## Decision
Adopt a **Hexagonal (Ports & Adapters)** layout under `src/callcenter_rag/` with typed `Protocol` boundaries for `Retriever`, `Reranker`, and `Generator`:
- Core runtime requires **zero third-party packages** (Python 3.12 stdlib + SQLite).
- Local adapters run immediately offline: `HybridRetriever`, `HeuristicReranker`, `ExtractiveGroundedGenerator`, `ThreadingHTTPServer`, `AuditLogger` (JSONL), and `FeedbackStore` (SQLite).
- Optional extras in `pyproject.toml` (`pdf`, `openai`, `api`, `ui`, `dev`) enable drop-in production integrations (`pypdf`, OpenAI, FastAPI, Streamlit) without altering `RAGService`.

## Consequences
- **Positive:** Reproducible local end-to-end execution, instant CI unit/eval tests, minimal container attack surface, clear upgrade path for cloud deployments.
- **Tradeoff:** Local `NGramVectorRetriever` is weaker semantically than transformer embeddings and stdlib `ThreadingHTTPServer` lacks async concurrency and middleware ecosystems (replaced by FastAPI/Uvicorn in production).
