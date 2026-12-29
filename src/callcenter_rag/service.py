"""Main orchestrator tying guardrails, hybrid retrieval, reranking, generation, verification, and audit logs."""

from __future__ import annotations

import time
from typing import Any

from .config import AppConfig
from .feedback import FeedbackStore
from .generation import Generator, build_generator, build_live_assist, compute_confidence
from .guardrails import detect_prompt_injection, redact_pii, verify_citations
from .observability import AuditLogger, new_trace_id
from .reranking import HeuristicReranker, Reranker
from .retrieval import HybridRetriever
from .schemas import AnswerResponse, FeedbackEvent, QueryRequest


class RAGService:
    """Stateless-friendly application service exposing query(), submit_feedback(), and metrics()."""

    def __init__(
        self,
        cfg: AppConfig,
        retriever: HybridRetriever | None = None,
        reranker: Reranker | None = None,
        generator: Generator | None = None,
        audit_logger: AuditLogger | None = None,
        feedback_store: FeedbackStore | None = None,
    ) -> None:
        self.cfg = cfg
        self.retriever = retriever or HybridRetriever.from_index_file(cfg.paths.corpus_index_path, cfg.retrieval)
        self.reranker = reranker or HeuristicReranker(cfg.reranking)
        self.generator = generator or build_generator(cfg.generation)
        self.audit_logger = audit_logger or AuditLogger(cfg.paths.audit_log_path)
        self.feedback_store = feedback_store or FeedbackStore(cfg.paths.feedback_db_path)
        self.system_prompt = cfg.load_prompt_template()

    def query(self, req: QueryRequest) -> AnswerResponse:
        trace_id = new_trace_id()
        t_start = time.perf_counter()
        stage_ms: dict[str, float] = {}

        # 1. Input Guardrails: PII redaction + prompt-injection check
        t0 = time.perf_counter()
        redaction = redact_pii(req.query)
        safe_query = redaction.text
        injection_flagged, _ = detect_prompt_injection(safe_query)
        stage_ms["guardrails"] = round((time.perf_counter() - t0) * 1000, 2)

        # 2. Hybrid Retrieval (BM25 + n-gram vector RRF) with RBAC category filter
        t0 = time.perf_counter()
        top_k = req.top_k or self.cfg.retrieval.top_k
        allowed_cats = self.cfg.allowed_categories(req.role)
        candidates = self.retriever.search(safe_query, top_k=top_k, allowed_categories=allowed_cats)
        stage_ms["retrieve"] = round((time.perf_counter() - t0) * 1000, 2)

        # 3. Reranking with live HITL feedback signal boosts
        t0 = time.perf_counter()
        fb_scores = self.feedback_store.get_chunk_scores()
        ranked = self.reranker.rerank(safe_query, candidates, top_k=top_k, feedback_scores=fb_scores)
        stage_ms["rerank"] = round((time.perf_counter() - t0) * 1000, 2)

        # 4. Confidence calibration & conservative abstention
        confidence = compute_confidence(safe_query, ranked)
        abstained = False
        abstain_reason: str | None = None
        provider_used = self.generator.name

        t0 = time.perf_counter()
        if injection_flagged:
            abstained = True
            abstain_reason = "prompt_injection_detected"
            answer = (
                "Query blocked by safety guardrails: potential prompt-injection pattern detected. "
                "Please rephrase as a direct banking policy question."
            )
            provider_used = "guardrail_block"
        elif not ranked or confidence < self.cfg.generation.min_confidence:
            abstained = True
            abstain_reason = "low_confidence"
            if ranked:
                recs = ", ".join(f"{c.chunk.title} (p. {c.chunk.page})" for c in ranked[:2])
                answer = (
                    f"I do not have enough confidence ({confidence:.2f}) in the indexed policy corpus to synthesize "
                    f"an answer. Please review: {recs}, or escalate to Compliance."
                )
            else:
                answer = (
                    "No authorized policy passages were found for your role and query. "
                    "Please verify your role access or escalate to Compliance."
                )
            provider_used = "abstention_fallback"
        else:
            raw_answer = self.generator.generate(safe_query, ranked, self.system_prompt)
            # 5. Output Guardrails: redact any accidental PII + strict citation check
            answer = redact_pii(raw_answer).text
            if self.cfg.generation.strict_citations:
                ok, cited_refs = verify_citations(answer, max_ref=len(ranked))
                if not ok:
                    abstained = True
                    abstain_reason = f"invalid_citations:{cited_refs}"
                    answer = (
                        "Generated output failed citation verification and was withheld for safety. "
                        "Please inspect the retrieved source excerpts directly."
                    )
                    provider_used = "citation_guard_fallback"
        stage_ms["generate_and_verify"] = round((time.perf_counter() - t0) * 1000, 2)

        # Build citations + evidence payloads
        citations = []
        evidence = []
        for ref, item in enumerate(ranked, start=1):
            cit = item.citation_dict
            cit["ref"] = ref
            citations.append(cit)
            evidence.append(
                {
                    "ref": ref,
                    "chunk_id": item.chunk.id,
                    "source": item.chunk.source,
                    "title": item.chunk.title,
                    "page": item.chunk.page,
                    "category": item.chunk.category,
                    "version_tag": item.chunk.version_tag,
                    "text": item.chunk.text[: self.cfg.generation.max_evidence_chars],
                    "reasons": list(item.reasons),
                }
            )

        prompts, responses = (
            build_live_assist(req.role, ranked, abstained)
            if req.include_live_assist
            else ([], [])
        )
        total_ms = round((time.perf_counter() - t_start) * 1000, 2)

        resp = AnswerResponse(
            trace_id=trace_id,
            answer=answer,
            confidence=confidence,
            abstained=abstained,
            abstain_reason=abstain_reason,
            citations=citations,
            evidence=evidence,
            suggested_prompts=prompts,
            suggested_responses=responses,
            provider=provider_used,
            prompt_version=self.cfg.prompt_version,
            role=req.role,
            pii_redacted_counts=redaction.counts,
            injection_flagged=injection_flagged,
            stage_latency_ms=stage_ms,
            total_latency_ms=total_ms,
        )

        # 6. Structured Audit Log (never stores raw PII!)
        self.audit_logger.log_trace(
            {
                "trace_id": trace_id,
                "agent_id": req.agent_id,
                "role": req.role,
                "query_redacted": safe_query,
                "retrieved_chunk_ids": [c.chunk.id for c in ranked],
                "top_score": round(ranked[0].final_score, 4) if ranked else 0.0,
                "confidence": confidence,
                "abstained": abstained,
                "abstain_reason": abstain_reason,
                "injection_flagged": injection_flagged,
                "pii_redacted_counts": redaction.counts,
                "provider": provider_used,
                "prompt_version": self.cfg.prompt_version,
                "stage_latency_ms": stage_ms,
                "total_latency_ms": total_ms,
            }
        )
        return resp

    def submit_feedback(self, event: FeedbackEvent) -> dict[str, Any]:
        row_id = self.feedback_store.record(event)
        return {"id": row_id, "trace_id": event.trace_id, "status": "recorded"}

    def metrics(self) -> dict[str, Any]:
        return {
            "corpus_chunks": len(self.retriever.chunks),
            "provider": self.generator.name,
            "prompt_version": self.cfg.prompt_version,
            "audit": self.audit_logger.summary_metrics(),
            "feedback": self.feedback_store.stats(),
        }
