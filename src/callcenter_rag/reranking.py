"""Reranking layer: heuristic + HITL feedback-boosted reranker behind a pluggable Protocol."""

from __future__ import annotations

from typing import Protocol

from .config import RerankingConfig
from .retrieval import tokenize
from .schemas import ScoredChunk


class Reranker(Protocol):
    def rerank(
        self,
        query: str,
        candidates: list[ScoredChunk],
        top_k: int,
        feedback_scores: dict[str, int] | None = None,
    ) -> list[ScoredChunk]:
        ...


class HeuristicReranker:
    """Combines RRF rank score with exact-phrase, title match, version preference, and HITL boosts.

    In production cloud deployments, replace or chain this with a cross-encoder
    (e.g., BGE-Reranker / Cohere Rerank) trained on curated agent feedback pairs.
    """

    def __init__(self, cfg: RerankingConfig) -> None:
        self.cfg = cfg

    def rerank(
        self,
        query: str,
        candidates: list[ScoredChunk],
        top_k: int,
        feedback_scores: dict[str, int] | None = None,
    ) -> list[ScoredChunk]:
        if not self.cfg.enabled:
            return candidates[:top_k]

        q_low = query.lower().strip()
        q_tokens = set(tokenize(query))
        fb = feedback_scores or {}
        rescored: list[ScoredChunk] = []

        for item in candidates:
            boost = 0.0
            reasons: list[str] = []
            text_low = item.chunk.text.lower()
            title_low = item.chunk.title.lower()

            # Check for exact bigram or short phrase match
            q_words = [w for w in q_low.split() if len(w) > 2]
            bigrams = [" ".join(q_words[i : i + 2]) for i in range(len(q_words) - 1)]
            if q_low and len(q_low) >= 6 and q_low in text_low:
                boost += self.cfg.exact_phrase_boost
                reasons.append("exact_query_match")
            elif any(bg in text_low for bg in bigrams):
                boost += self.cfg.exact_phrase_boost * 0.6
                reasons.append("phrase_match")

            if q_tokens:
                title_overlap = len(q_tokens & set(tokenize(title_low))) / len(q_tokens)
                if title_overlap > 0:
                    boost += self.cfg.title_match_boost * title_overlap
                    reasons.append("title_match")

            if item.chunk.version_tag == "current":
                boost += self.cfg.current_version_boost
                reasons.append("current_version")

            if item.chunk.is_toc_like:
                boost -= self.cfg.toc_penalty
                reasons.append("toc_penalty")

            net_fb = fb.get(item.chunk.id, 0)
            fb_boost = 0.0
            if net_fb != 0:
                fb_boost = max(
                    -self.cfg.max_feedback_boost,
                    min(self.cfg.max_feedback_boost, net_fb * self.cfg.feedback_boost_scale),
                )
                boost += fb_boost
                reasons.append(f"feedback:{net_fb:+d}")

            final_score = max(0.0, item.rrf_score + boost)
            rescored.append(
                ScoredChunk(
                    chunk=item.chunk,
                    bm25_score=item.bm25_score,
                    vector_score=item.vector_score,
                    rrf_score=item.rrf_score,
                    rerank_score=boost,
                    final_score=final_score,
                    feedback_boost=fb_boost,
                    reasons=tuple(reasons),
                )
            )

        rescored.sort(key=lambda c: c.final_score, reverse=True)
        return rescored[:top_k]
