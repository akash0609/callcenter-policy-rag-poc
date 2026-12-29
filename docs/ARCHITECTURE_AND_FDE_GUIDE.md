# Banking Call-Center RAG — Production Architecture & FDE Guide

This document equips you to run, defend, and ship this project as both a **Forward Deployed Engineer (FDE)** running a client pilot and an **AI Architect** explaining every design tradeoff.

---

## 1. What Makes a RAG Project "Worth Shipping"

Most RAG demos stop at *PDF → chunk → vector DB → LLM*. In regulated banking, that is **not shippable**. Shipping requires **eight production pillars**:

| Pillar | What's Implemented Locally (Zero Downloads) | Production Cloud Swap-In |
|---|---|---|
| **1. Data Governance & Provenance** | SHA-256 `manifest.json`, `ingest_report.json`, empty/unindexed PDF detection, version tagging (`current`/`legacy`/`standard`), PII redaction at ingest | S3/Blob Object Lock + DLP scanner + automated approval workflow |
| **2. Hybrid Retrieval & RBAC** | `BM25Retriever` (exact CFR/acronyms) + `NGramVectorRetriever` (cosine similarity) fused via **RRF**, category-level RBAC filter per agent role | OpenSearch / Azure AI Search / Qdrant with dense embeddings (`text-embedding-3-large` / BGE) + row-level ACLs |
| **3. Reranking & Freshness** | `HeuristicReranker` (phrase, title, `current` version preference, TOC penalty, live HITL feedback boosts) | Cross-encoder reranker (BGE-Reranker / Cohere Rerank) trained on curated agent feedback |
| **4. Guardrails & Safety** | Input/output PII redaction (SSN, card, email, phone, account), prompt-injection detector, strict `[N]` citation verifier | Microsoft Presidio / AWS Comprehend PII + LLM guardrail classifier + VPC PrivateLink |
| **5. Abstention & Calibration** | Multi-signal `compute_confidence()` (coverage + cosine + BM25) with conservative escalation fallback | Calibrated isotonic/Platt probability model on audited enterprise query set |
| **6. Prompt & Config Versioning** | External `configs/default.json` + versioned `configs/prompts/grounded_qa_v1.txt` stamped on every trace | Prompt registry + A/B canary routing + feature flags |
| **7. Observability & HITL Loop** | Structured JSONL `audit_traces.jsonl` (zero raw PII) + per-stage latency + SQLite `feedback.db` feeding chunk boosts | OpenTelemetry + Prometheus/Grafana + SIEM export (7-year WORM retention) + curator review queue |
| **8. Automated Eval Gate & Ops** | `evals/golden_queries.jsonl` + `eval_report.md` (Hit@K, MRR, Groundedness, Abstention, PII, Injection, P95 latency) + GitHub Actions CI + Dockerfile | Scheduled nightly evals on 200+ SME-audited queries + blue/green deploys + rollback alerts |

---

## 2. System Architecture

```mermaid
flowchart LR
    subgraph Offline["Offline Ingestion Pipeline"]
        PDF["Local OCC PDFs (or index.json)"] --> ING["ingestion.py<br/>SHA-256 + Normalize + PII Redact"]
        ING --> CHK["Overlap Chunker<br/>200w / 40w overlap + Dedup"]
        CHK --> IDX["corpus_index.json<br/>+ manifest.json + ingest_report.json"]
    end

    subgraph Online["Online Serving Pipeline (RAGService)"]
        Q["Agent Query + Role"] --> G1["Guardrails<br/>PII Redact + Injection Check"]
        G1 --> RET["HybridRetriever (RRF)<br/>BM25 + Vector + RBAC Filter"]
        RET --> RRK["HeuristicReranker<br/>Phrase + Version + HITL Boost"]
        RRK --> CONF["Confidence Calibration"]
        CONF -->|Below threshold or blocked| ABS["Conservative Fallback<br/>+ Escalation Prompts"]
        CONF -->|Grounded| GEN["Generator Port<br/>Extractive / OpenAI"]
        GEN --> G2["Output Guardrails<br/>PII Redact + Citation Verify"]
        G2 --> RESP["AnswerResponse<br/>Citations + Live-Assist"]
        ABS --> RESP
    end

    subgraph Loop["Audit, HITL & Eval Loop"]
        RESP --> AUD["audit_traces.jsonl<br/>(no raw PII)"]
        RESP --> FB["feedback.db (SQLite)"]
        FB -.->|chunk_signals| RRK
        EV["evals.py + golden_queries.jsonl"] -.->|CI Gate| Online
    end

    IDX --> RET
```

---

## 3. Repository Structure

```text
rag_callcenter_poc/
├── pyproject.toml                  # src-layout packaging + optional extras (pdf, openai, api, ui, dev)
├── .env.example                    # Documented runtime env vars (no secrets)
├── .gitignore                      # Excludes runtime artifacts, *.db, .env
├── Dockerfile                      # Non-root Python 3.12 container with HEALTHCHECK
├── .github/workflows/ci.yml        # Automated unit tests + eval regression gate
├── configs/
│   ├── default.json                # All knobs: chunking, RRF weights, RBAC, thresholds, SLA
│   └── prompts/grounded_qa_v1.txt  # Versioned system prompt with anti-injection rules
├── evals/
│   └── golden_queries.jsonl        # Grounded in-scope + OOS + PII + prompt-injection suite
├── src/callcenter_rag/
│   ├── config.py                   # Typed AppConfig + env overrides
│   ├── schemas.py                  # Domain contracts (Chunk, ScoredChunk, AnswerResponse, FeedbackEvent)
│   ├── guardrails.py               # Deterministic PII redaction, injection check, citation verifier
│   ├── ingestion.py                # Manifest, normalization, TOC skip, overlap chunking, dedup
│   ├── retrieval.py                # BM25 + NGramVector + weighted RRF + RBAC filtering
│   ├── reranking.py                # Heuristic + HITL feedback-boosted reranker
│   ├── generation.py               # Extractive local + optional OpenAI + confidence + live-assist
│   ├── observability.py            # Structured JSONL audit logger + P50/P95 metrics
│   ├── feedback.py                 # Thread-safe SQLite feedback store + chunk signal aggregator
│   ├── service.py                  # End-to-end RAGService orchestrator
│   ├── api.py                      # REST API (/healthz, /readyz, /v1/query, /v1/feedback, /v1/metrics)
│   ├── evals.py                    # Offline evaluation harness + Markdown/JSON scorecard
│   └── cli.py                      # Unified CLI: ingest, query, feedback, eval, metrics, serve
├── tests/                          # Zero-dependency unittest suite (compatible with pytest)
└── docs/
    ├── ARCHITECTURE_AND_FDE_GUIDE.md
    ├── RUNBOOK.md
    └── adr/                        # Architecture Decision Records (001, 002, 003)
```

> Legacy MVP files (`src/app.py`, `src/rag.py`, `src/occ_corpus.py`) are preserved untouched so you can compare the MVP before/after side-by-side in interviews or client reviews.

---

## 4. End-to-End FDE Demo Script (Zero Downloads, 5 Minutes)

Run these commands in PowerShell from `rag_callcenter_poc`:

```powershell
$py = "C:\Users\akash\AppData\Roaming\uv\python\cpython-3.12.12-windows-x86_64-none\python.exe"
$env:PYTHONPATH = "src"

# 1. Verify code quality & contracts
& $py -m unittest discover -s tests -p "test_*.py" -v

# 2. Run provenance-tracked ingestion (reuses local index.json + hashes local PDFs)
& $py -m callcenter_rag.cli ingest --source-mode index --input-index data/index.json

# 3. Run the automated evaluation & safety regression gate
& $py -m callcenter_rag.cli eval --fail-on-regression

# 4. Run a live banking query with PII (watch redaction + citations + live-assist)
& $py -m callcenter_rag.cli query "Customer SSN 123-45-6789 asked about adverse action under FCRA and ECOA" --role general_agent

# 5. Record agent feedback (closes the HITL loop)
& $py -m callcenter_rag.cli feedback --trace-id <TRACE_ID> --rating 1 --reason helpful --chunk-id <CHUNK_ID>

# 6. Start the production-style REST API server
& $py -m callcenter_rag.cli serve --host 127.0.0.1 --port 8080
```

Then hit the live endpoints from a second terminal:
- `GET http://127.0.0.1:8080/healthz` (liveness probe)
- `GET http://127.0.0.1:8080/readyz` (readiness probe — confirms corpus loaded)
- `POST http://127.0.0.1:8080/v1/query` with `{"query": "...", "role": "collections_specialist"}`
- `POST http://127.0.0.1:8080/v1/feedback`
- `GET http://127.0.0.1:8080/v1/metrics`
- `GET http://127.0.0.1:8080/v1/evals/latest`

---

## 5. AI Architect Talking Points (Questions You'll Get Asked)

1. **"Why hybrid retrieval instead of pure vector search?"**
   Banking policies are full of exact identifiers (`12 CFR 536.30`, `ASC Topic 326`, `FAS 114`, `FCRA`). Dense embeddings blur exact clause IDs; BM25 nails them. Fusing both with **RRF** combines semantic recall and lexical precision without fragile score-scale normalization (see `docs/adr/001-hybrid-retrieval-rrf.md`).
2. **"Why not call an LLM for everything?"**
   An extractive grounded generator gives zero-hallucination verification, instant sub-50ms local latency, and zero PII egress. When approved cloud LLM access is enabled (`OPENAI_API_KEY`), it slots cleanly behind the `Generator` Protocol while keeping the exact same citation verifier and abstention fallback.
3. **"How do you prevent hallucinations and silent staleness?"**
   Three layers: (a) `version_tag` (`current` vs `legacy`, e.g., OCC `ACL` vs legacy OTS `ALLL`), (b) calibrated `compute_confidence()` abstention threshold when coverage/similarity drops, and (c) strict post-generation citation checking ensuring every `[N]` maps to a retrieved chunk.
4. **"How do you prove to Compliance nothing leaked?"**
   Deterministic PII redaction runs *before* indexing, *before* retrieval/LLM calls, *after* generation, and *before* writing `audit_traces.jsonl` or `feedback.db`. Every query gets a traceable `trace_id`, prompt version, role, retrieved chunk IDs, and stage latencies.
5. **"How do you move from this laptop POC to 30,000+ Chase documents?"**
   Keep `RAGService`, `configs/`, `evals/`, and `schemas/` intact. Swap only three adapters:
   - `ingestion.py` → cloud document pipeline (Docling/Textract for OCR/tables + Presidio DLP + event-driven delta re-indexing)
   - `retrieval.py` → managed hybrid vector index (OpenSearch / Qdrant / Bedrock KB) with pre-filter document ACLs
   - `api.py` + `observability.py` → FastAPI behind API Gateway with OIDC/JWT, OpenTelemetry, and PostgreSQL/WORM audit store
   Gate every model/prompt/chunking change against the CI evaluation harness before canary rollout.
