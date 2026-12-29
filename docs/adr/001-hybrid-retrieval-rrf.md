# ADR-001: Hybrid Retrieval with Reciprocal Rank Fusion (RRF)

- **Status:** Accepted
- **Date:** 2026-12-27

## Context
Banking regulatory documents contain two distinct query profiles:
1. Exact identifiers and legal terminology (`12 CFR 536.30`, `ASC Topic 326`, `FAS 114`, `FCRA`, `CECL`).
2. Paraphrased natural-language questions from call-center agents during live customer calls.

Pure dense retrieval misses exact clause references; pure keyword search struggles with phrasing variations and morphological differences.

## Decision
Implement a `HybridRetriever` that combines:
- **Okapi BM25** (lexical precision for acronyms, section numbers, and exact policy phrases).
- **Vector Cosine Similarity** (word tokens, bigrams, and character 4-grams in zero-dep local mode; swappable to neural embeddings + ANN vector DB in cloud mode).
- **Weighted Reciprocal Rank Fusion (RRF)** (`bm25_weight=0.6`, `vector_weight=0.4`, `rrf_k=60`) so score calibration differences across retrievers never dominate rankings.

RBAC category pre-filtering executes *inside* retrieval so unauthorized chunks never enter reranking or LLM context.

## Consequences
- **Positive:** Robust recall on both regulatory citations and natural phrasing; rank-based fusion avoids brittle min-max score hacks; zero risk of cross-role leakage into the generator prompt.
- **Tradeoff:** Slight extra latency per query (two index scans + fusion), easily kept well under 2s SLA and scalable via managed hybrid search (OpenSearch/Qdrant) at 30k+ docs.
