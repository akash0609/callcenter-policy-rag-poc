---
name: run-callcenter-rag
description: Run, test, evaluate, query, or serve the local Call-Center Policy RAG POC (`src/callcenter_rag/`) without the user touching the terminal. Activate when the user asks to run this POC, start the RAG server/UI, run evals or tests, ingest the corpus, query policies, submit feedback, or check metrics.
---

# Run Call-Center Policy RAG POC

Use the zero-dependency Python 3.12 runtime from the repo root. Never use `python` from PATH (Windows Store stub) or `learning_track/.../.venv`.

```powershell
$py = "C:\Users\akash\AppData\Roaming\uv\python\cpython-3.12.12-windows-x86_64-none\python.exe"
$env:PYTHONPATH = "src"
```

## Available Actions

Pick the action matching the user's request (or run 1 → 2 → 3 → 4 for a full run):

1. **Tests (`unittest`, ~0.7s):**
   ```powershell
   & $py -m unittest discover -s tests -p "test_*.py" -v
   ```

2. **Ingest (zero downloads, reuses `data/index.json` + SHA-256 over `data/occ_handbook/*.pdf`):**
   ```powershell
   & $py -m callcenter_rag.cli ingest --source-mode index --input-index data/index.json
   ```

3. **Offline Eval & Safety Gate (writes `artifacts/runtime/eval_report.{json,md}`):**
   ```powershell
   & $py -m callcenter_rag.cli eval --fail-on-regression
   ```

4. **Start REST API + Interactive Web Console (as a daemon background task):**
   ```powershell
   & $py -m callcenter_rag.cli serve --host 127.0.0.1 --port 8080
   ```
   - Set `IsDaemon: true` when starting via `run_command`.
   - Tell the user to open **`http://127.0.0.1:8080/`** (plain `http://`, not `https://`).
   - Endpoints: `GET /healthz`, `GET /readyz`, `GET /v1/metrics`, `GET /v1/evals/latest`, `POST /v1/query`, `POST /v1/feedback`.

5. **Single Policy Query:**
   ```powershell
   & $py -m callcenter_rag.cli query "<question>" --role <role>
   ```
   Valid roles: `general_agent`, `collections_specialist`, `fraud_specialist`, `risk_analyst`, `compliance_admin`.

6. **Record HITL Feedback / Check Metrics:**
   ```powershell
   & $py -m callcenter_rag.cli feedback --trace-id <TRACE_ID> --rating <1|-1> --reason <tag> --chunk-id <CHUNK_ID>
   & $py -m callcenter_rag.cli metrics
   ```

## Reporting Rules
- Summarize key results concisely: test pass count, eval gate status (`Hit@1`, `Hit@5`, `MRR`, `Abstention`, `PII`, `Injection`, `P95 ms`), and the live URL if started.
- Do not install packages or download models/PDFs unless explicitly requested.
