---
title: RAG for Call-Center Specialists — PRD
stepsCompleted:
  - step-01-init
---

# RAG for Call-Center Specialists — Product Requirements Document

Date: 2026-08-23

Summary
- Build a Retrieval-Augmented Generation (RAG) system on top of ~30,000 Chase policy documents to assist call-center specialists (multiple specialist roles) with: quick recommendations when listening to calls, ad-hoc Q&A, and a human-in-loop feedback loop that improves retrieval and reduces hallucinations over time.

Goals
- Deliver an MVP that: (1) returns accurate, provenance-backed answers to agent queries, (2) provides inline suggested questions and responses during live calls, and (3) captures agent feedback to improve future results.
- Reduce average handle time (AHT) and first-call resolution (FCR) regression risk by improving agent access to policy knowledge.

Stakeholders
- Product: Collections/Contact Center PM
- Engineering: ML infra, Backend, Frontend
- Compliance & Legal: Policy owners at Chase
- Operations: Call-center managers and trainers

Primary Use Cases
1. Live-assist: while listening to or joining a call, an agent queries the system or receives suggested prompts and suggested responses tailored to the customer's issue and agent role.
2. Q&A: agents ask natural-language questions (freeform) and receive concise answers with provenance and links to policy docs.
3. Feedback loop: agents flag bad/incorrect responses, annotate better answers, and those signals improve retrieval, reranking, or prompt templates.

Scope (MVP)
- Ingest and index the 30k policy documents (sanitized, access-controlled).
- Compute embeddings and store in a vector database (e.g., Chroma, Pinecone, Milvus, or FAISS via cloud-hosted solution).
- Implement a retriever + generator pipeline: top-K retrieval + LLM answer generation with source citations.
- Provide a simple web UI or agent desktop plugin for Q&A and live suggestions.
- Capture feedback events (thumbs up/down, corrected answer, free-text note) and store them for offline retraining and reranker tuning.

Architecture (high level)
- Ingestion: document normalization, chunking, deduping, metadata extraction (policy id, effective date, department, jurisdiction).
- Indexing: embedding model (open-source or managed), vector DB, metadata store.
- Retrieval: dense retriever returning top-N candidate chunks with metadata.
- RAG layer: LLM (private or managed) that conditions on retrieved chunks and generates answers; include citation snippets and confidence score.
- QnA UI: role-aware interface that shows agent-specific prompts, suggested follow-ups, and quick answer templates.
- Feedback pipeline: event capture → storage (feedback DB) → automated labeling/curation → retraining / reranker parameter updates.

Data & Privacy
- Source data: ~30k policy documents from Chase (sensitive). Data must be sanitized and access-controlled.
- PII handling: strip or tokenise any PII in documents and transcripts before indexing. Comply with Chase privacy rules and internal policy.

Human-in-Loop Design
- Immediate capture: agents can mark responses as correct/incorrect and supply corrected text.
- Lightweight annotation UI for quick corrections and reason selection (e.g., outdated, wrong doc, ambiguous).
- Batch processing: curated feedback forms labeled and used to update reranking weights or to fine-tune a supervised re-ranker.

Hallucination Mitigations
- Always return provenance snippets with each answer.
- Prefer extractive answers where possible; avoid pure LLM-only synthesis without a citation.
- Use a reranker trained on historical QnA and feedback to surface higher-quality chunks.
- Implement confidence thresholding and fallbacks to “I don’t know — refer to policy X” when below threshold.

Operational Requirements
- Latency: retrieval + generation within a target SLA (e.g., <2s retrieval, <3s generation for quick suggestions).
- Availability: 99.9% for production; scaled staging environment for training experiments.
- Auditability: log all queries, retrieved docs, model outputs, and feedback with traceable IDs.

Success Metrics
- Reduction in average handle time (AHT) by X% (baseline to measure).
- Increase in agent-reported helpfulness (survey) to >Y%.
- Reduction in hallucination rate measured via periodic audits.

Milestones / Roadmap
1. Week 0–2: Project setup, data access approvals, toy ingestion pipeline.
2. Week 3–6: Full ingestion and indexing, simple retriever + generator proof-of-concept.
3. Week 7–10: UI prototype for agents, feedback capture pipeline.
4. Week 11–14: Reranker + feedback-driven improvements, internal pilot.
5. Week 15+: Scale, monitoring, compliance sign-off, rollout.

Risks and Mitigations
- Data sensitivity: perform thorough data governance review and PII scrubbing.
- Hallucination risk: implement conservative defaults and provenance-first answers.
- Compliance: involve legal early and keep human-in-loop safety net.

Open Questions
- Which embedding/LLM provider is approved for Chase data? (vendor selection)
- Where will vector DB be hosted (on-prem vs cloud)?
- What agent desktop integrations are available and permitted?

Artifacts
- `artifacts/architecture.md` — architecture notes and diagram placeholder.

Acceptance Criteria (MVP)
- AC-1: Given a policy question, the system returns an answer with at least one provenance citation and a relevance score; precision on audited queries >= 85%.
- AC-2: Live-assist mode surfaces up to 3 suggested agent prompts and 2 concise suggested responses within the SLA for quick suggestions.
- AC-3: Feedback actions (thumbs up/down, corrected text) are persisted and visible within the feedback console within 5 minutes of submission.
- AC-4: When confidence is below threshold, the system returns a conservative fallback recommending specific policy documents rather than a synthesized answer.

Monitoring, Logging & Observability
- Query logs: store query text, agent id, role, retrieved doc IDs, reranker scores, final answer, latency, and confidence score.
- Feedback logs: persist feedback event type, corrected text (if provided), timestamp, and user id.
- Metrics: AHT, FCR, query latency percentiles (P50/P95), feedback rate, and measured hallucination rate from periodic audits.
- Alerts: data-pipeline failures, vector DB errors, sudden drop in retrieval precision, and confidence-rate regressions.

Compliance, Security & Data Handling
- Data access: restrict ingestion and indexing steps to approved service accounts; encryption at rest and in transit required.
- PII: detect and redact PII from documents and call transcripts before indexing. Store raw transcripts only in an access-controlled audit store.
- Retention: define retention policy for feedback and query logs per Chase rules; default: 7 years for audit data unless compliance dictates otherwise.
- Approvals: involve Compliance & Legal before connecting live transcripts or agent desktops to the system.

Human-in-Loop Feedback Workflow (detailed)
1. Agent receives answer and clicks: Accept / Reject / Edit.
2. If Edit: agent submits corrected answer plus a reason tag (outdated / wrong-section / ambiguous / other).
3. Events are queued into Feedback Store and labeled for curator review.
4. Curators triage high-value feedback into a training set for reranker or supervised re-ranker fine-tuning; lower-value signals adjust simple heuristics (e.g., boost by policy effective date).
5. Periodic retraining jobs (weekly or biweekly) update reranker parameters; deployment follows standard ML staging and validation gating.

UX Notes & Example Flows
- Q&A panel: single-shot question box + inline provenance with links to policy sections; role-aware templates for agents (collections specialist, fraud specialist).
- Live-assist card: auto-suggested prompts based on call context (agent role, call metadata, selected transcript snippet) with one-click insert into agent chat box.
- Feedback micro-interaction: one-click thumbs + optional 1-line correction. Keep friction minimal to encourage adoption.

Next Steps
- Define minimal acceptance test cases and a small audit set of 200 queries for baseline measurement.
- Begin scaffolding ingestion and embedding scripts (prototype with 1,000 documents).
- Design simple UI mocks for agent flows and feedback capture.

