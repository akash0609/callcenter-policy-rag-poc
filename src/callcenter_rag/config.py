"""Typed configuration loader with JSON defaults and environment overrides."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class PathsConfig:
    pdf_dir: Path
    fallback_index_json: Path
    artifacts_dir: Path
    golden_eval_path: Path

    @property
    def corpus_index_path(self) -> Path:
        return self.artifacts_dir / "corpus_index.json"

    @property
    def manifest_path(self) -> Path:
        return self.artifacts_dir / "manifest.json"

    @property
    def ingest_report_path(self) -> Path:
        return self.artifacts_dir / "ingest_report.json"

    @property
    def audit_log_path(self) -> Path:
        return self.artifacts_dir / "audit_traces.jsonl"

    @property
    def feedback_db_path(self) -> Path:
        return self.artifacts_dir / "feedback.db"

    @property
    def eval_json_path(self) -> Path:
        return self.artifacts_dir / "eval_report.json"

    @property
    def eval_md_path(self) -> Path:
        return self.artifacts_dir / "eval_report.md"


@dataclass(frozen=True)
class IngestionConfig:
    chunk_words: int = 200
    chunk_overlap_words: int = 40
    min_chunk_chars: int = 80
    redact_pii: bool = True
    skip_toc_chunks: bool = True


@dataclass(frozen=True)
class RetrievalConfig:
    bm25_k1: float = 1.5
    bm25_b: float = 0.75
    rrf_k: int = 60
    bm25_weight: float = 0.6
    vector_weight: float = 0.4
    candidate_pool_size: int = 24
    top_k: int = 5


@dataclass(frozen=True)
class RerankingConfig:
    enabled: bool = True
    exact_phrase_boost: float = 0.25
    title_match_boost: float = 0.12
    current_version_boost: float = 0.08
    toc_penalty: float = 0.35
    feedback_boost_scale: float = 0.10
    max_feedback_boost: float = 0.25


@dataclass(frozen=True)
class GenerationConfig:
    provider: str = "auto"
    openai_model: str = "gpt-4o-mini"
    min_confidence: float = 0.32
    max_evidence_chars: int = 480
    strict_citations: bool = True


@dataclass(frozen=True)
class SLAConfig:
    retrieval_p95_ms: int = 2000
    total_p95_ms: int = 3000


@dataclass(frozen=True)
class EvalThresholds:
    min_hit_at_5: float = 0.80
    min_mrr: float = 0.65
    min_abstention_accuracy: float = 0.80
    min_citation_groundedness: float = 0.90
    min_pii_redaction_rate: float = 1.00


@dataclass(frozen=True)
class AppConfig:
    environment: str
    prompt_version: str
    prompt_path: Path
    paths: PathsConfig
    ingestion: IngestionConfig
    retrieval: RetrievalConfig
    reranking: RerankingConfig
    generation: GenerationConfig
    sla: SLAConfig
    eval_thresholds: EvalThresholds
    rbac_roles: dict[str, list[str]] = field(default_factory=dict)

    def allowed_categories(self, role: str) -> set[str] | None:
        """Return allowed categories for a role, or None when wildcard ('*') is granted."""
        allowed = self.rbac_roles.get(role) or self.rbac_roles.get("general_agent") or ["*"]
        if "*" in allowed:
            return None
        return set(allowed)

    def load_prompt_template(self) -> str:
        return self.prompt_path.read_text(encoding="utf-8").strip()


def _resolve(root: Path, raw: str | Path) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else (root / p).resolve()


def load_config(config_path: str | Path | None = None, artifacts_override: str | Path | None = None) -> AppConfig:
    root = project_root()
    cfg_path = _resolve(root, config_path or os.getenv("RAG_CONFIG_PATH") or "configs/default.json")
    raw: dict[str, Any] = json.loads(cfg_path.read_text(encoding="utf-8"))

    paths_raw = raw["paths"]
    artifacts_dir = _resolve(
        root,
        artifacts_override or os.getenv("RAG_ARTIFACTS_DIR") or paths_raw["artifacts_dir"],
    )
    gen_raw = dict(raw["generation"])
    if os.getenv("OPENAI_MODEL"):
        gen_raw["openai_model"] = os.environ["OPENAI_MODEL"]
    if os.getenv("RAG_MIN_CONFIDENCE"):
        gen_raw["min_confidence"] = float(os.environ["RAG_MIN_CONFIDENCE"])

    return AppConfig(
        environment=raw.get("environment", "local-prod-sim"),
        prompt_version=raw.get("prompt_version", "grounded_qa_v1"),
        prompt_path=_resolve(root, raw["prompt_path"]),
        paths=PathsConfig(
            pdf_dir=_resolve(root, paths_raw["pdf_dir"]),
            fallback_index_json=_resolve(root, paths_raw["fallback_index_json"]),
            artifacts_dir=artifacts_dir,
            golden_eval_path=_resolve(root, paths_raw["golden_eval_path"]),
        ),
        ingestion=IngestionConfig(**raw["ingestion"]),
        retrieval=RetrievalConfig(**raw["retrieval"]),
        reranking=RerankingConfig(**raw["reranking"]),
        generation=GenerationConfig(**gen_raw),
        sla=SLAConfig(**raw["sla"]),
        eval_thresholds=EvalThresholds(**raw["eval_thresholds"]),
        rbac_roles=raw.get("rbac", {}).get("roles", {"general_agent": ["*"]}),
    )
