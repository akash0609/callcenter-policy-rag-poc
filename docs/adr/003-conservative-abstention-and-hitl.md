# ADR-003: Conservative Abstention, Citation Verification & HITL Feedback Loop

- **Status:** Accepted
- **Date:** 2026-12-27

## Context
In regulated banking call centers, a confident hallucination is far more costly than a graceful escalation. Furthermore, static RAG indexes degrade when policies are superseded (e.g., legacy `ALLL` vs current `ACL/CECL`).

## Decision
1. **Calibrated Abstention:** Score confidence from query-term coverage, cosine similarity, and BM25 strength; return a conservative escalation fallback when below `min_confidence` (`0.55`, calibrated from offline eval separation between OOS max `0.480` and in-scope min `0.795`).
2. **Strict Citation Verification:** Post-process generated answers to verify every `[N]` reference resolves to a real retrieved chunk. Withhold the synthesis if verification fails.
3. **Version Awareness:** Tag chunks as `current`, `legacy`, or `standard` during ingestion and boost `current` versions in reranking while surfacing legacy warnings in agent live-assist templates.
4. **Closed-Loop Feedback:** Persist thumbs up/down, reason tags, and PII-redacted corrections in SQLite linked by `trace_id`, automatically aggregating bounded `chunk_signals` that gently adjust reranking (and feed curator review for supervised reranker training).

## Consequences
- **Positive:** Measurably lower hallucination risk, traceable audit trail, continuous improvement without immediate LLM fine-tuning.
- **Tradeoff:** Higher abstention rate on loosely worded queries until thresholds are calibrated against a 200+ query SME-audited evaluation set.
