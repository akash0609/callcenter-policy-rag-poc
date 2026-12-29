# AGENTS.md — Call-Center Policy RAG POC

Lean repository guide for coding agents. Keep this file short; deep docs live in `docs/` and `FDE_AI_ARCHITECT_GUIDE.html`.

## Runtime & Commands (Windows PowerShell)
- Python runtime (zero third-party deps required for core):
  `$py = "C:\Users\akash\AppData\Roaming\uv\python\cpython-3.12.12-windows-x86_64-none\python.exe"`
- Always set `$env:PYTHONPATH = "src"` before running modules.
- Do **not** use `python` from PATH (hits Windows Store stub) or `learning_track/.../.venv` (broken `pyvenv.cfg`).
- Do **not** install packages, download large models, or fetch more PDFs unless the user asks.

```powershell
# Tests (10/10, stdlib unittest, ~0.7s)
& $py -m unittest discover -s tests -p "test_*.py" -v

# Ingest (zero-download mode reusing local data/index.json + SHA-256 over data/occ_handbook/*.pdf)
& $py -m callcenter_rag.cli ingest --source-mode index --input-index data/index.json

# Offline eval & safety regression gate (writes artifacts/runtime/eval_report.{json,md})
& $py -m callcenter_rag.cli eval --fail-on-regression

# Query / Metrics / Serve (UI at http://127.0.0.1:8080/)
& $py -m callcenter_rag.cli query "<question>" --role general_agent
& $py -m callcenter_rag.cli metrics
& $py -m callcenter_rag.cli serve --host 127.0.0.1 --port 8080
```

## Architecture Map (Ports & Adapters — `src/callcenter_rag/`)
- `schemas.py` — Typed domain dataclasses (`Chunk`, `ScoredChunk`, `QueryRequest`, `AnswerResponse`, `FeedbackEvent`).
- `config.py` — Loads `configs/default.json` + env overrides + `allowed_categories(role)` RBAC helper.
- `guardrails.py` — `redact_pii()`, `detect_prompt_injection()`, `verify_citations()`.
- `ingestion.py` — SHA-256 manifest, normalization, TOC skipping, overlap chunking (`200w/40w`), PII redaction, category/version tags.
- `retrieval.py` — `BM25Retriever` + `NGramVectorRetriever` (`cos >= 0.03` floor) + RRF `HybridRetriever` with RBAC pre-filtering.
- `reranking.py` — `HeuristicReranker` (phrase/title/`current` version/TOC penalty + SQLite HITL boosts).
- `generation.py` — `compute_confidence()`, `ExtractiveGroundedGenerator` (default offline), optional `OpenAIGenerator`, `build_live_assist()`.
- `observability.py` — Append-only JSONL `AuditLogger` (redacted queries only) + P50/P95 helpers.
- `feedback.py` — Thread-safe SQLite `FeedbackStore` (`contextlib.closing()` required for Windows handle cleanup).
- `service.py` — `RAGService` orchestrator (`query`, `submit_feedback`, `metrics`).
- `api.py` / `ui.py` — Stdlib REST API (`/`, `/ui`, `/healthz`, `/readyz`, `/v1/query`, `/v1/feedback`, `/v1/metrics`, `/v1/evals/latest`) + HTML demo console.
- `evals.py` / `cli.py` — Eval harness (`evals/golden_queries.jsonl`) and unified CLI entrypoint.

## Skip Scanning These Paths
- `data/occ_handbook/` (27 binary PDFs), `data/occ_probe/`
- `artifacts/runtime/` (generated runtime JSON/DB/JSONL, gitignored)
- `from chatgpt/`, `learning_track/` (reference archives/old venv)
- `src/app.py`, `src/rag.py`, `src/occ_corpus.py` (legacy MVP — leave untouched unless asked)

## Non-Negotiable Rules
1. Keep core `src/callcenter_rag/` zero-dependency (Python 3.12 stdlib); cloud integrations go behind optional imports/extras in `pyproject.toml`.
2. Never log, store, or commit raw PII or API keys. Redact PII before indexing, before LLM calls, after generation, and before writing audit/feedback records.
3. Enforce RBAC pre-filtering *inside* retrieval, never in prompts.
4. Close SQLite connections explicitly (`contextlib.closing(...)`) so Windows temp cleanup and tests never hit file locks.
5. After changing retrieval, reranking, guardrails, prompts, or `configs/default.json`, run both `unittest` and `eval --fail-on-regression`.
6. Update `docs/adr/` when making significant architectural changes.
