RAG Call Center POC: OCC Handbook MVP
=====================================

This folder contains two runnable versions over the public OCC Comptroller's Handbook (safe stand-in corpus for the original 30k-document call-center vision):

1. **Production-structured pipeline (`src/callcenter_rag/`) — recommended:** Zero-dependency core with SHA-256 provenance, PII redaction, prompt-injection blocking, hybrid BM25 + vector retrieval (RRF), RBAC filtering, reranking, calibrated abstention, citation verification, SQLite HITL feedback loop, JSONL audit logging, CI eval gate, REST API, and interactive browser console.
2. **Legacy Streamlit MVP (`src/app.py`, `src/rag.py`, `src/occ_corpus.py`):** Kept untouched for before/after comparison.

Quickstart: Production-Structured POC (Zero Downloads, PowerShell)
------------------------------------------------------------------

```powershell
cd e:\Gen_AI_Projects_POCs\banking_agentic_ai\POCs\rag_callcenter_poc
$py = "C:\Users\akash\AppData\Roaming\uv\python\cpython-3.12.12-windows-x86_64-none\python.exe"
$env:PYTHONPATH = "src"

# 1. Run unit & integration tests
& $py -m unittest discover -s tests -p "test_*.py" -v

# 2. Ingest local corpus (reuses existing data/index.json + hashes the 27 PDFs)
& $py -m callcenter_rag.cli ingest --source-mode index --input-index data/index.json

# 3. Run offline evaluation & safety gate (writes artifacts/runtime/eval_report.md)
& $py -m callcenter_rag.cli eval --fail-on-regression

# 4. Run a CLI query (includes fake PII to show redaction in action)
& $py -m callcenter_rag.cli query "Customer SSN 123-45-6789 asked what adverse action means under FCRA." --role general_agent

# 5. Start the REST API + interactive web console
& $py -m callcenter_rag.cli serve --host 127.0.0.1 --port 8080
```

Then open **`http://127.0.0.1:8080/`** (plain `http://`, not `https://`) in your browser.
API endpoints: `GET /healthz`, `GET /readyz`, `GET /v1/metrics`, `GET /v1/evals/latest`, `POST /v1/query`, `POST /v1/feedback`.

- Optional feedback via CLI: `& $py -m callcenter_rag.cli feedback --trace-id <TRACE_ID> --rating 1 --reason helpful --chunk-id <CHUNK_ID>`
- Optional metrics via CLI: `& $py -m callcenter_rag.cli metrics`
- Optional OpenAI synthesis: install `openai` and set `$env:OPENAI_API_KEY = "..."` (otherwise runs fully offline via extractive mode).
- Guides: `FDE_AI_ARCHITECT_GUIDE.html` (interactive visual guide), `docs/ARCHITECTURE_AND_FDE_GUIDE.md`, `docs/RUNBOOK.md`, and `docs/adr/`.

Legacy MVP Files & Quickstart
-----------------------------

This original MVP downloads up to 15 OCC PDFs, extracts page-aware chunks, retrieves locally, and optionally uses an OpenAI model to synthesize a cited answer.

Files:
- `prd.md` — Product Requirements Document (MVP + roadmap).
- `artifacts/architecture.md` — High-level architecture and data flow.
- `src/occ_corpus.py` — OCC catalog discovery, download, manifest, and SHA-256 provenance.
- `src/rag.py` — PDF extraction, chunking, local retrieval, confidence fallback, and optional generation.
- `src/app.py` — Streamlit Q&A UI with source pages.
- `requirements.txt` — MVP dependencies.

Quickstart (PowerShell):

```powershell
cd POCs/rag_callcenter_poc
python -m pip install -r requirements.txt
python src/occ_corpus.py --limit 15
python -c "from pathlib import Path; from src.rag import build_index; print(build_index(Path('data/occ_handbook'), Path('data/index.json')))"
streamlit run src/app.py
```

The downloader records the exact source URL, title, byte count, and SHA-256 in `data/occ_handbook/manifest.json`. The public catalog may contain fewer than 1,000 PDFs; the command reports discovered versus downloaded counts and never invents documents. The local answer path works without an API key by showing retrieved evidence. Set `OPENAI_API_KEY` and optionally `OPENAI_MODEL` only when approved data handling permits model use.

This is an MVP, not a compliance-approved production assistant. Before connecting private Chase policies or live call transcripts, add access control, PII redaction, audit logging, retention controls, evaluation queries, hybrid retrieval, and legal/compliance approval.

Related standalone POC
-----------------------

The `POCs/call_center_rag_dummy_docs` folder contains a separate hands-on semantic RAG project from the `from chatgpt` package. Its policy files are synthetic training data and must not be treated as real bank policies.

Use the projects in this order:

1. **OCC MVP (this folder):** learn provenance, page-aware PDF extraction, local keyword retrieval, confidence fallback, and citation display using a public corpus.
2. **Dummy-docs RAG (`POCs/call_center_rag_dummy_docs`):** learn chunking, sentence-transformer embeddings, FAISS similarity search, and grounded prompt construction using synthetic Markdown policies.
3. **Bedrock path:** after AWS access and budget are confirmed, move the synthetic policies to S3 and compare managed Bedrock Knowledge Base retrieval with the local implementation.
4. **SageMaker classifier:** study a separate policy-category classification task; SageMaker is not the place for PDF chunking or vector retrieval.

The dummy-docs POC uses the existing workspace Python environment. Install its `requirements.txt` only when a dependency is missing; it no longer creates or contains a separate virtual environment.
