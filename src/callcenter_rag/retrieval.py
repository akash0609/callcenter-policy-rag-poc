"""Hybrid retrieval layer: BM25 sparse + n-gram TF-IDF vector cosine + Reciprocal Rank Fusion (RRF)."""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Protocol

from .config import RetrievalConfig
from .schemas import Chunk, ScoredChunk

TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9'/-]*")
STOPWORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "how",
        "in", "is", "it", "of", "on", "or", "that", "the", "this", "to", "what",
        "when", "where", "which", "who", "will", "with", "should", "does", "do",
    }
)


def tokenize(text: str) -> list[str]:
    return [t.lower() for t in TOKEN_RE.findall(text) if len(t) > 1 and t.lower() not in STOPWORDS]


def _char_ngrams(text: str, n: int = 4) -> list[str]:
    compact = re.sub(r"\s+", " ", text.lower()).strip()
    if len(compact) < n:
        return [compact] if compact else []
    return [compact[i : i + n] for i in range(0, len(compact) - n + 1)]


class Retriever(Protocol):
    def search(self, query: str, top_k: int, allowed_categories: set[str] | None = None) -> list[ScoredChunk]:
        ...


class BM25Retriever:
    """Okapi BM25 lexical retriever tuned for policy acronyms, CFR references, and exact terms."""

    def __init__(self, chunks: list[Chunk], k1: float = 1.5, b: float = 0.75) -> None:
        self.chunks = chunks
        self.k1 = k1
        self.b = b
        self._doc_tfs: list[Counter[str]] = []
        self._doc_lens: list[int] = []
        df: Counter[str] = Counter()

        for chunk in chunks:
            toks = tokenize(f"{chunk.title} {chunk.text}")
            tf = Counter(toks)
            self._doc_tfs.append(tf)
            self._doc_lens.append(len(toks))
            df.update(tf.keys())

        self._n = len(chunks)
        self._avgdl = (sum(self._doc_lens) / self._n) if self._n else 1.0
        self._idf = {
            term: math.log(1.0 + (self._n - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }

    def score_all(self, query: str, allowed_categories: set[str] | None = None) -> list[tuple[int, float]]:
        q_terms = tokenize(query)
        if not q_terms or not self._n:
            return []
        scored: list[tuple[int, float]] = []
        for idx, tf in enumerate(self._doc_tfs):
            if allowed_categories is not None and self.chunks[idx].category not in allowed_categories:
                continue
            dl = self._doc_lens[idx]
            denom_norm = self.k1 * (1.0 - self.b + self.b * (dl / self._avgdl))
            score = 0.0
            for term in q_terms:
                f = tf.get(term, 0)
                if f:
                    score += self._idf[term] * ((f * (self.k1 + 1.0)) / (f + denom_norm))
            if score > 0.0:
                scored.append((idx, score))
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored


class NGramVectorRetriever:
    """Zero-dependency sparse-vector cosine retriever (word + char n-grams) implementing the dense port.

    Swap this adapter for OpenAI/SentenceTransformer embeddings + FAISS/Qdrant/Chroma in cloud deployments
    without changing the HybridRetriever or RAGService interface.
    """

    def __init__(self, chunks: list[Chunk]) -> None:
        self.chunks = chunks
        self._doc_vecs: list[dict[str, float]] = []
        self._doc_norms: list[float] = []
        df: Counter[str] = Counter()
        raw_tfs: list[Counter[str]] = []

        for chunk in chunks:
            toks = tokenize(f"{chunk.title} {chunk.text}")
            # Weight word tokens + bigrams + compact char 4-grams for typo/morphology tolerance
            bigrams = [f"{toks[i]}_{toks[i+1]}" for i in range(len(toks) - 1)]
            grams = _char_ngrams(" ".join(toks[:80]), n=4)
            tf = Counter(toks)
            tf.update(bigrams)
            tf.update(g for g in grams if " " not in g)
            raw_tfs.append(tf)
            df.update(tf.keys())

        n = len(chunks)
        self._idf = {term: math.log((n + 1.0) / (freq + 1.0)) + 1.0 for term, freq in df.items()}
        for tf in raw_tfs:
            vec = {t: (1.0 + math.log(c)) * self._idf[t] for t, c in tf.items()}
            norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
            self._doc_vecs.append(vec)
            self._doc_norms.append(norm)

    def _query_vec(self, query: str) -> tuple[dict[str, float], float]:
        toks = tokenize(query)
        bigrams = [f"{toks[i]}_{toks[i+1]}" for i in range(len(toks) - 1)]
        grams = _char_ngrams(" ".join(toks), n=4)
        tf = Counter(toks)
        tf.update(bigrams)
        tf.update(g for g in grams if " " not in g)
        vec = {
            t: (1.0 + math.log(c)) * self._idf[t]
            for t, c in tf.items()
            if t in self._idf
        }
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        return vec, norm

    def score_all(self, query: str, allowed_categories: set[str] | None = None) -> list[tuple[int, float]]:
        q_vec, q_norm = self._query_vec(query)
        if not q_vec:
            return []
        scored: list[tuple[int, float]] = []
        for idx, d_vec in enumerate(self._doc_vecs):
            if allowed_categories is not None and self.chunks[idx].category not in allowed_categories:
                continue
            dot = sum(w * d_vec[t] for t, w in q_vec.items() if t in d_vec)
            if dot > 0.0:
                cos = dot / (q_norm * self._doc_norms[idx])
                if cos >= 0.03:
                    scored.append((idx, cos))
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored


class HybridRetriever:
    """Combines BM25 and vector similarity via weighted Reciprocal Rank Fusion (RRF)."""

    def __init__(self, chunks: list[Chunk], cfg: RetrievalConfig) -> None:
        self.chunks = chunks
        self.cfg = cfg
        self.bm25 = BM25Retriever(chunks, k1=cfg.bm25_k1, b=cfg.bm25_b)
        self.vector = NGramVectorRetriever(chunks)

    @classmethod
    def from_index_file(cls, index_path: Path, cfg: RetrievalConfig) -> "HybridRetriever":
        raw = json.loads(index_path.read_text(encoding="utf-8"))
        chunks = [Chunk.from_dict(item) for item in raw]
        return cls(chunks, cfg)

    def search(
        self,
        query: str,
        top_k: int | None = None,
        allowed_categories: set[str] | None = None,
    ) -> list[ScoredChunk]:
        pool = self.cfg.candidate_pool_size
        bm25_hits = self.bm25.score_all(query, allowed_categories)[:pool]
        vec_hits = self.vector.score_all(query, allowed_categories)[:pool]

        bm25_scores = {idx: score for idx, score in bm25_hits}
        vec_scores = {idx: score for idx, score in vec_hits}
        rrf_scores: dict[int, float] = {}

        for rank, (idx, _) in enumerate(bm25_hits, start=1):
            rrf_scores[idx] = rrf_scores.get(idx, 0.0) + self.cfg.bm25_weight / (self.cfg.rrf_k + rank)
        for rank, (idx, _) in enumerate(vec_hits, start=1):
            rrf_scores[idx] = rrf_scores.get(idx, 0.0) + self.cfg.vector_weight / (self.cfg.rrf_k + rank)

        max_rrf = (self.cfg.bm25_weight + self.cfg.vector_weight) / (self.cfg.rrf_k + 1)
        ranked = sorted(rrf_scores.items(), key=lambda item: item[1], reverse=True)
        limit = top_k or self.cfg.top_k

        results: list[ScoredChunk] = []
        for idx, rrf in ranked[: max(limit, pool)]:
            normalized = min(1.0, rrf / max_rrf) if max_rrf else 0.0
            results.append(
                ScoredChunk(
                    chunk=self.chunks[idx],
                    bm25_score=bm25_scores.get(idx, 0.0),
                    vector_score=vec_scores.get(idx, 0.0),
                    rrf_score=normalized,
                    final_score=normalized,
                )
            )
        return results
