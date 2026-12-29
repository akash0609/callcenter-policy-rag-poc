# Operations Runbook — `callcenter-rag`

## 1. Service Health & Endpoints
- `GET /healthz` — Liveness probe (`200 OK` if process is responsive).
- `GET /readyz` — Readiness probe (`200 OK` only when `chunks_loaded > 0`; `503` otherwise).
- `GET /v1/metrics` — Live audit summary (total queries, abstention rate, PII redactions, injection blocks, P50/P95 latency) and feedback acceptance rate.
- `GET /v1/evals/latest` — Latest offline evaluation scorecard JSON.

## 2. Target SLAs & Alert Thresholds
| Signal | Target | Action When Breached |
|---|---|---|
| Total Latency P95 | ≤ 3,000 ms (local < 100 ms) | Inspect `stage_latency_ms` in `audit_traces.jsonl` (retrieve vs rerank vs LLM) |
| Retrieval Latency P95 | ≤ 2,000 ms | Reduce `candidate_pool_size` or shard vector index |
| Abstention Rate | 5%–25% (baseline-dependent) | Sudden spike → check index health / missing docs; drop to 0% → threshold too loose |
| Injection Blocks | Tracked per hour | Investigate agent/client session ID; escalate repeat attempts to SecOps |
| PII Redaction Gate | 100% pass in CI | **Block deployment immediately** if `< 1.0` |
| Eval Hit@5 / MRR | Hit@5 ≥ 0.80, MRR ≥ 0.65 | **Block deployment** and inspect `artifacts/runtime/eval_report.md` |

## 3. Common Incident Playbooks
### A. `/readyz` returns `503`
1. Verify `artifacts/runtime/corpus_index.json` exists and is non-empty.
2. Re-run `python -m callcenter_rag.cli ingest --source-mode index --input-index data/index.json`.
3. Check `artifacts/runtime/ingest_report.json` for `empty_or_unindexed_pdfs`.

### B. Answer quality regresses after config/prompt change
1. Run `python -m callcenter_rag.cli eval --fail-on-regression`.
2. Diff `configs/default.json` and `configs/prompts/` against the previous known-good version.
3. Roll back `prompt_version` / config and verify `eval_report.md` returns to `PASS`.

### C. Feedback database shows bad policy surfaced repeatedly
1. Query recent negative events via `FeedbackStore.list_recent()` or SQLite CLI (`artifacts/runtime/feedback.db`).
2. Confirm whether the source document has `version_tag == "legacy"`.
3. Add a targeted test case to `evals/golden_queries.jsonl` before re-indexing or tuning `reranking`.

## 4. Pre-Production Security & Compliance Sign-Off Checklist
- [ ] Replace demo header-based `X-Agent-Role` with OIDC/JWT verified against enterprise IdP.
- [ ] Replace regex PII redaction with enterprise DLP / Presidio + NER covering names, addresses, and DOBs.
- [ ] Move `audit_traces.jsonl` to immutable append-only audit storage (7-year retention per banking policy).
- [ ] Enable TLS termination, VPC egress allow-lists, and secret manager (zero `.env` files in prod).
- [ ] Complete Legal & Compliance review of approved LLM vendor data-processing agreement (zero-retention / no-training).
- [ ] Expand `evals/golden_queries.jsonl` from the starter suite to 200+ SME-curated queries covering edge cases.
