"""Generation adapters (offline extractive + optional OpenAI), confidence calibration, and live-assist."""

from __future__ import annotations

import os
import re
from typing import Protocol

from .config import GenerationConfig
from .retrieval import tokenize
from .schemas import ScoredChunk


class Generator(Protocol):
    name: str

    def generate(self, query: str, chunks: list[ScoredChunk], system_prompt: str) -> str:
        ...


def compute_confidence(query: str, ranked: list[ScoredChunk]) -> float:
    """Compute a calibrated 0..1 confidence score combining lexical coverage, cosine, and fusion rank.

    Unlike naive rank-only scoring, this actively drops on out-of-scope queries so abstention triggers reliably.
    """
    if not ranked:
        return 0.0
    top = ranked[0]
    q_terms = set(tokenize(query))
    if not q_terms:
        return 0.0

    # Lexical coverage of query terms in top-3 passages
    combined_text = " ".join(f"{c.chunk.title} {c.chunk.text}" for c in ranked[:3])
    doc_terms = set(tokenize(combined_text))
    coverage = len(q_terms & doc_terms) / len(q_terms)

    # Cosine signal (typically 0.05..0.55 for in-domain sparse n-gram vectors)
    vec_signal = min(1.0, top.vector_score / 0.30)
    # BM25 signal (typically 3..15+ for strong keyword matches)
    bm25_signal = min(1.0, top.bm25_score / 8.0)

    raw = 0.45 * coverage + 0.30 * vec_signal + 0.25 * bm25_signal
    # Penalize severe mismatch if almost no meaningful query terms appear
    if coverage < 0.34:
        raw *= 0.55
    return round(min(1.0, max(0.0, raw)), 3)


def _best_sentences(query: str, text: str, max_chars: int) -> str:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    if not sentences:
        return text[:max_chars].strip()
    q_terms = set(tokenize(query))
    scored = sorted(
        enumerate(sentences),
        key=lambda pair: (len(q_terms & set(tokenize(pair[1]))), -pair[0]),
        reverse=True,
    )
    selected = sorted(scored[:2], key=lambda pair: pair[0])
    joined = " ".join(s for _, s in selected)
    return (joined[:max_chars].rstrip() + "...") if len(joined) > max_chars else joined


class ExtractiveGroundedGenerator:
    """Deterministic zero-dependency generator that quotes top evidence with inline [N] citations."""

    name = "extractive_local"

    def __init__(self, max_evidence_chars: int = 420) -> None:
        self.max_evidence_chars = max_evidence_chars

    def generate(self, query: str, chunks: list[ScoredChunk], system_prompt: str) -> str:
        lines = ["Based on the retrieved OCC policy handbook passages:"]
        for ref, item in enumerate(chunks[:3], start=1):
            excerpt = _best_sentences(query, item.chunk.text, self.max_evidence_chars)
            lines.append(f"- {excerpt} [{ref}]")
        lines.append("Verify final guidance against the cited policy section before advising a customer.")
        return "\n".join(lines)


class OpenAIGenerator:
    """Optional cloud LLM synthesizer enabled only when OPENAI_API_KEY and openai package are available."""

    def __init__(self, model: str = "gpt-4o-mini") -> None:
        self.model = model
        self.name = f"openai:{model}"

    def generate(self, query: str, chunks: list[ScoredChunk], system_prompt: str) -> str:
        from openai import OpenAI  # type: ignore[import-not-found]

        context = "\n\n".join(
            f"[{ref}] ({item.chunk.title}, page {item.chunk.page}, version={item.chunk.version_tag})\n{item.chunk.text}"
            for ref, item in enumerate(chunks, start=1)
        )
        client = OpenAI()
        response = client.chat.completions.create(
            model=self.model,
            temperature=0.0,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"Question: {query}\n\nPolicy Passages:\n{context}"},
            ],
        )
        return (response.choices[0].message.content or "").strip()


def build_generator(cfg: GenerationConfig) -> Generator:
    if cfg.provider == "openai" or (cfg.provider == "auto" and os.getenv("OPENAI_API_KEY")):
        try:
            import openai  # noqa: F401
            return OpenAIGenerator(model=cfg.openai_model)
        except ImportError:
            pass
    return ExtractiveGroundedGenerator(max_evidence_chars=cfg.max_evidence_chars)


def build_live_assist(role: str, ranked: list[ScoredChunk], abstained: bool) -> tuple[list[str], list[str]]:
    """Return up to 3 suggested follow-up prompts and 2 concise agent response templates (PRD AC-2)."""
    if abstained or not ranked:
        return (
            [
                "Can you confirm the exact product type or regulation name the customer is asking about?",
                "Should this case be escalated to a Compliance Officer or Policy Owner?",
                "Is there a specific transaction date or effective policy version involved?",
            ],
            [
                "I want to make sure I give you the exact policy guidance. Let me confirm this with our specialist team before finalizing.",
                "Our current policy reference does not cover this scenario clearly, so I am escalating it for written verification.",
            ],
        )
    top_title = ranked[0].chunk.title
    top_page = ranked[0].chunk.page
    legacy_note = " (Note: verify whether a newer handbook version supersedes this legacy booklet.)" if ranked[0].chunk.version_tag == "legacy" else ""
    prompts = [
        f"Check exceptions or definitions in {top_title} (p. {top_page}).",
        f"Does the customer's situation involve a recent amendment or role-specific control ({role})?",
        "Confirm no sensitive PII is included in case notes before logging resolution.",
    ]
    responses = [
        f"Per {top_title} (p. {top_page}), here is the applicable guidance I can share with you.{legacy_note}",
        f"I have verified this against our policy documentation ({top_title}, p. {top_page}) and can walk through the next steps.",
    ]
    return prompts, responses
