"""Typed domain contracts shared across ingestion, retrieval, generation, evals, and API."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class Chunk:
    id: str
    doc_id: str
    source: str
    title: str
    page: int
    chunk_index: int
    category: str
    version_tag: str
    text: str
    word_count: int
    is_toc_like: bool = False
    sha256: str = ""
    pii_redacted_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Chunk":
        return cls(**data)


@dataclass(frozen=True)
class ScoredChunk:
    chunk: Chunk
    bm25_score: float = 0.0
    vector_score: float = 0.0
    rrf_score: float = 0.0
    rerank_score: float = 0.0
    final_score: float = 0.0
    feedback_boost: float = 0.0
    reasons: tuple[str, ...] = ()

    @property
    def citation_dict(self) -> dict[str, Any]:
        return {
            "ref": 0,  # populated at response assembly
            "chunk_id": self.chunk.id,
            "source": self.chunk.source,
            "title": self.chunk.title,
            "page": self.chunk.page,
            "category": self.chunk.category,
            "version_tag": self.chunk.version_tag,
            "score": round(self.final_score, 4),
            "bm25_score": round(self.bm25_score, 4),
            "vector_score": round(self.vector_score, 4),
            "rerank_score": round(self.rerank_score, 4),
        }


@dataclass(frozen=True)
class RedactionResult:
    text: str
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def total_redactions(self) -> int:
        return sum(self.counts.values())


@dataclass(frozen=True)
class QueryRequest:
    query: str
    role: str = "general_agent"
    agent_id: str = "anonymous"
    top_k: int | None = None
    include_live_assist: bool = True
    call_context: str = ""


@dataclass(frozen=True)
class AnswerResponse:
    trace_id: str
    answer: str
    confidence: float
    abstained: bool
    abstain_reason: str | None
    citations: list[dict[str, Any]]
    evidence: list[dict[str, Any]]
    suggested_prompts: list[str]
    suggested_responses: list[str]
    provider: str
    prompt_version: str
    role: str
    pii_redacted_counts: dict[str, int]
    injection_flagged: bool
    stage_latency_ms: dict[str, float]
    total_latency_ms: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class FeedbackEvent:
    trace_id: str
    rating: int  # +1 accept/helpful, -1 reject/unhelpful
    agent_id: str = "anonymous"
    role: str = "general_agent"
    reason_tag: str = "other"  # outdated | wrong_section | ambiguous | hallucination | helpful | other
    corrected_answer: str = ""
    chunk_ids: list[str] = field(default_factory=list)
    note: str = ""
    timestamp: str = ""
