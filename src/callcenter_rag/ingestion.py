"""Production-structured ingestion: provenance manifest, normalization, PII redaction, overlap chunking."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from .config import IngestionConfig
from .guardrails import redact_pii
from .observability import utc_now_iso
from .schemas import Chunk

_CATEGORY_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("credit_losses", ("acl", "alll", "credit loss", "allowance", "impairment")),
    ("consumer_protection", ("fair credit", "fcra", "depository", "consumer protection", "truth")),
    ("internal_controls", ("internal control", "segregation", "custody", "asset management")),
    ("commercial_lending", ("commercial lending", "leveraged lending", "receivable", "inventory financing")),
    ("insurance", ("insurance",)),
    ("cra", ("community reinvestment", "cra")),
    ("securitization", ("securitization", "derivative", "hedging", "investment securit", "equity investment")),
]

_DOT_LEADER_RE = re.compile(r"\.{5,}")
_MULTISPACE_RE = re.compile(r"[ \t\r\f\v]+")
_BROKEN_WORD_RE = re.compile(r"\b(pu rchase|compone nts|codificati on|securitizati on|instituti on)\b", re.I)


def clean_title(filename: str) -> str:
    stem = Path(filename).stem
    stem = re.sub(r"(_Our_websites|_Overview_.*|_PDF.*|_Cover_Letter.*|_\._.*)", "", stem)
    stem = stem.replace("_", " ").strip(" .-_")
    return stem[:120] or Path(filename).stem[:120]


def infer_category(filename: str, sample_text: str = "") -> str:
    haystack = f"{filename} {sample_text[:300]}".lower().replace("_", " ")
    for category, keywords in _CATEGORY_RULES:
        if any(kw in haystack for kw in keywords):
            return category
    return "general_policy"


def infer_version_tag(filename: str, sample_text: str = "") -> str:
    low_name = filename.lower()
    low_text = sample_text[:500].lower()
    if "previous" in low_name or "alll_pdf" in low_name or "office of thrift supervision" in low_text:
        return "legacy"
    if "comptroller" in low_text or "version 1.0" in low_text:
        return "current"
    return "standard"


def is_toc_like(text: str) -> bool:
    if len(_DOT_LEADER_RE.findall(text)) >= 2:
        return True
    if "table of contents" in text.lower() and text.count(".") > 25:
        return True
    return False


def normalize_text(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')
    text = _BROKEN_WORD_RE.sub(lambda m: m.group(0).replace(" ", ""), text)
    text = _MULTISPACE_RE.sub(" ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def chunk_words_with_overlap(words: list[str], chunk_words: int, overlap_words: int) -> list[list[str]]:
    if not words:
        return []
    step = max(1, chunk_words - max(0, overlap_words))
    result: list[list[str]] = []
    for start in range(0, len(words), step):
        window = words[start : start + chunk_words]
        if window:
            result.append(window)
        if start + chunk_words >= len(words):
            break
    return result


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _build_chunks_from_pages(
    pages_by_source: dict[str, dict[int, str]],
    cfg: IngestionConfig,
    file_hashes: dict[str, str],
) -> tuple[list[Chunk], dict[str, Any]]:
    chunks: list[Chunk] = []
    seen_hashes: set[str] = set()
    skipped_toc = 0
    skipped_short = 0
    deduped = 0
    total_pii_redactions = 0
    category_counts: Counter[str] = Counter()
    version_counts: Counter[str] = Counter()

    for source in sorted(pages_by_source):
        doc_id = hashlib.sha1(source.encode("utf-8")).hexdigest()[:12]
        title = clean_title(source)
        doc_hash = file_hashes.get(source, "")
        pages = pages_by_source[source]
        first_text = next(iter(pages.values()), "")
        category = infer_category(source, first_text)
        version_tag = infer_version_tag(source, first_text)

        chunk_idx = 0
        for page_num in sorted(pages):
            raw_text = normalize_text(pages[page_num])
            if not raw_text:
                continue
            words = raw_text.split()
            for window in chunk_words_with_overlap(words, cfg.chunk_words, cfg.chunk_overlap_words):
                text = " ".join(window).strip()
                if len(text) < cfg.min_chunk_chars:
                    skipped_short += 1
                    continue
                toc_flag = is_toc_like(text)
                if cfg.skip_toc_chunks and toc_flag:
                    skipped_toc += 1
                    continue

                pii_count = 0
                if cfg.redact_pii:
                    red = redact_pii(text)
                    text = red.text
                    pii_count = red.total_redactions
                    total_pii_redactions += pii_count

                content_hash = _sha256_text(text.lower())
                if content_hash in seen_hashes:
                    deduped += 1
                    continue
                seen_hashes.add(content_hash)

                chunks.append(
                    Chunk(
                        id=f"{doc_id}:p{page_num}:c{chunk_idx}",
                        doc_id=doc_id,
                        source=source,
                        title=title,
                        page=page_num,
                        chunk_index=chunk_idx,
                        category=category,
                        version_tag=version_tag,
                        text=text,
                        word_count=len(text.split()),
                        is_toc_like=toc_flag,
                        sha256=doc_hash or content_hash,
                        pii_redacted_count=pii_count,
                    )
                )
                category_counts[category] += 1
                version_counts[version_tag] += 1
                chunk_idx += 1

    stats = {
        "total_sources_indexed": len(pages_by_source),
        "total_chunks": len(chunks),
        "skipped_toc_chunks": skipped_toc,
        "skipped_short_chunks": skipped_short,
        "deduped_chunks": deduped,
        "pii_redactions_applied": total_pii_redactions,
        "category_counts": dict(category_counts),
        "version_counts": dict(version_counts),
    }
    return chunks, stats


def _load_pages_from_index_json(index_json_path: Path) -> dict[str, dict[int, str]]:
    """Rebuild per-document, per-page text from an existing legacy data/index.json (zero downloads)."""
    raw_chunks = json.loads(index_json_path.read_text(encoding="utf-8"))
    grouped: dict[str, dict[int, list[str]]] = defaultdict(lambda: defaultdict(list))
    for item in raw_chunks:
        source = item["source"]
        page = int(item.get("page", 1))
        text = str(item.get("text", "")).strip()
        if text:
            grouped[source][page].append(text)
    return {
        src: {page: "\n".join(parts) for page, parts in pages.items()}
        for src, pages in grouped.items()
    }


def _load_pages_from_pdfs(pdf_dir: Path) -> tuple[dict[str, dict[int, str]], list[str]]:
    """Extract page text directly from local PDFs using optional pypdf dependency."""
    from pypdf import PdfReader  # type: ignore[import-not-found]

    pages_by_source: dict[str, dict[int, str]] = {}
    empty_sources: list[str] = []
    for pdf_path in sorted(pdf_dir.glob("*.pdf")):
        reader = PdfReader(str(pdf_path))
        page_map: dict[int, str] = {}
        for page_num, page in enumerate(reader.pages, start=1):
            extracted = (page.extract_text() or "").strip()
            if extracted:
                page_map[page_num] = extracted
        if page_map:
            pages_by_source[pdf_path.name] = page_map
        else:
            empty_sources.append(pdf_path.name)
    return pages_by_source, empty_sources


def run_ingestion(
    *,
    source_mode: str,
    pdf_dir: Path,
    input_index_path: Path,
    output_dir: Path,
    cfg: IngestionConfig,
) -> dict[str, Any]:
    """Run end-to-end ingestion and persist corpus_index.json, manifest.json, and ingest_report.json."""
    output_dir.mkdir(parents=True, exist_ok=True)
    file_hashes: dict[str, str] = {}
    manifest: list[dict[str, Any]] = []
    empty_or_unindexed: list[str] = []

    if pdf_dir.exists():
        for pdf_path in sorted(pdf_dir.glob("*.pdf")):
            sha = _sha256_file(pdf_path)
            file_hashes[pdf_path.name] = sha
            manifest.append(
                {
                    "filename": pdf_path.name,
                    "title": clean_title(pdf_path.name),
                    "bytes": pdf_path.stat().st_size,
                    "sha256": sha,
                    "category": infer_category(pdf_path.name),
                }
            )

    effective_mode = source_mode
    if source_mode == "auto":
        try:
            import pypdf  # noqa: F401
            effective_mode = "pdf" if pdf_dir.exists() else "index"
        except ImportError:
            effective_mode = "index"

    if effective_mode == "pdf":
        pages_by_source, empty_or_unindexed = _load_pages_from_pdfs(pdf_dir)
    elif effective_mode == "index":
        pages_by_source = _load_pages_from_index_json(input_index_path)
        all_pdfs = set(file_hashes.keys())
        empty_or_unindexed = sorted(all_pdfs - set(pages_by_source.keys()))
    else:
        raise ValueError(f"Unsupported source_mode: {source_mode!r}")

    chunks, stats = _build_chunks_from_pages(pages_by_source, cfg, file_hashes)

    index_path = output_dir / "corpus_index.json"
    manifest_path = output_dir / "manifest.json"
    report_path = output_dir / "ingest_report.json"

    index_path.write_text(
        json.dumps([c.to_dict() for c in chunks], ensure_ascii=False),
        encoding="utf-8",
    )
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    report = {
        "generated_at": utc_now_iso(),
        "source_mode": effective_mode,
        "chunk_words": cfg.chunk_words,
        "chunk_overlap_words": cfg.chunk_overlap_words,
        "pdf_files_discovered": len(manifest),
        "empty_or_unindexed_pdfs": empty_or_unindexed,
        **stats,
        "artifacts": {
            "corpus_index": str(index_path),
            "manifest": str(manifest_path),
        },
    }
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
