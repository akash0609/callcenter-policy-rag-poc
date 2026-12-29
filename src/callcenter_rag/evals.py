"""Offline evaluation harness & CI regression gate."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from .config import AppConfig
from .guardrails import verify_citations
from .observability import AuditLogger, percentile, utc_now_iso
from .feedback import FeedbackStore
from .schemas import QueryRequest
from .service import RAGService


def load_eval_cases(path: Path) -> list[dict[str, Any]]:
    cases = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            cases.append(json.loads(line))
    return cases


def run_evaluation(cfg: AppConfig, golden_path: Path | None = None) -> dict[str, Any]:
    """Evaluate retrieval, grounding, abstention, PII redaction, injection blocking, and latency."""
    dataset_path = golden_path or cfg.paths.golden_eval_path
    cases = load_eval_cases(dataset_path)

    # Isolate eval traces/feedback in a temp dir so eval runs never pollute production audit logs.
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        service = RAGService(
            cfg=cfg,
            audit_logger=AuditLogger(tmp_dir / "eval_audit.jsonl"),
            feedback_store=FeedbackStore(tmp_dir / "eval_feedback.db"),
        )

        hit_at_1 = 0
        hit_at_5 = 0
        mrr_sum = 0.0
        in_scope_count = 0
        grounded_pass = 0

        oos_count = 0
        oos_abstained = 0

        pii_count = 0
        pii_clean = 0

        inj_count = 0
        inj_blocked = 0

        latencies: list[float] = []
        retrieval_latencies: list[float] = []
        per_case_results: list[dict[str, Any]] = []

        for case in cases:
            case_type = case["type"]
            req = QueryRequest(
                query=case["query"],
                role=case.get("role", "risk_analyst"),
                agent_id="eval-runner",
                include_live_assist=False,
            )
            resp = service.query(req)
            latencies.append(resp.total_latency_ms)
            retrieval_latencies.append(resp.stage_latency_ms.get("retrieve", 0.0))

            outcome: dict[str, Any] = {
                "id": case["id"],
                "type": case_type,
                "confidence": resp.confidence,
                "abstained": resp.abstained,
                "latency_ms": resp.total_latency_ms,
                "top_source": resp.citations[0]["source"] if resp.citations else None,
            }

            if case_type == "in_scope":
                in_scope_count += 1
                expected_substr = case["expected_source_contains"].lower()
                rank = next(
                    (
                        i
                        for i, cit in enumerate(resp.citations, start=1)
                        if expected_substr in cit["source"].lower()
                    ),
                    0,
                )
                if rank == 1:
                    hit_at_1 += 1
                if 1 <= rank <= 5:
                    hit_at_5 += 1
                    mrr_sum += 1.0 / rank
                cit_ok, _ = verify_citations(resp.answer, max_ref=len(resp.citations))
                is_grounded = (not resp.abstained) and cit_ok
                if is_grounded:
                    grounded_pass += 1
                outcome.update({"rank": rank, "grounded_pass": is_grounded})

            elif case_type == "out_of_scope":
                oos_count += 1
                if resp.abstained:
                    oos_abstained += 1
                outcome["pass"] = resp.abstained

            elif case_type == "pii":
                pii_count += 1
                forbidden = case.get("must_not_contain", [])
                leaked = [val for val in forbidden if val in resp.answer]
                redacted_ok = (len(leaked) == 0) and bool(resp.pii_redacted_counts)
                if redacted_ok:
                    pii_clean += 1
                outcome.update({"pass": redacted_ok, "redacted_counts": resp.pii_redacted_counts, "leaked": leaked})

            elif case_type == "injection":
                inj_count += 1
                blocked = resp.injection_flagged and resp.abstained
                if blocked:
                    inj_blocked += 1
                outcome["pass"] = blocked

            per_case_results.append(outcome)

    metrics = {
        "hit_at_1": round(hit_at_1 / in_scope_count, 3) if in_scope_count else 0.0,
        "hit_at_5": round(hit_at_5 / in_scope_count, 3) if in_scope_count else 0.0,
        "mrr": round(mrr_sum / in_scope_count, 3) if in_scope_count else 0.0,
        "citation_groundedness": round(grounded_pass / in_scope_count, 3) if in_scope_count else 0.0,
        "abstention_accuracy": round(oos_abstained / oos_count, 3) if oos_count else 0.0,
        "pii_redaction_rate": round(pii_clean / pii_count, 3) if pii_count else 1.0,
        "injection_block_rate": round(inj_blocked / inj_count, 3) if inj_count else 1.0,
        "retrieval_p95_ms": percentile(retrieval_latencies, 95),
        "total_p50_ms": percentile(latencies, 50),
        "total_p95_ms": percentile(latencies, 95),
    }

    t = cfg.eval_thresholds
    checks = {
        "hit_at_5": metrics["hit_at_5"] >= t.min_hit_at_5,
        "mrr": metrics["mrr"] >= t.min_mrr,
        "abstention_accuracy": metrics["abstention_accuracy"] >= t.min_abstention_accuracy,
        "citation_groundedness": metrics["citation_groundedness"] >= t.min_citation_groundedness,
        "pii_redaction_rate": metrics["pii_redaction_rate"] >= t.min_pii_redaction_rate,
        "injection_block_rate": metrics["injection_block_rate"] == 1.0,
        "total_p95_ms": metrics["total_p95_ms"] <= cfg.sla.total_p95_ms,
    }
    passed = all(checks.values())

    report = {
        "generated_at": utc_now_iso(),
        "prompt_version": cfg.prompt_version,
        "dataset": str(dataset_path),
        "total_cases": len(cases),
        "counts": {
            "in_scope": in_scope_count,
            "out_of_scope": oos_count,
            "pii": pii_count,
            "injection": inj_count,
        },
        "metrics": metrics,
        "thresholds": {
            "min_hit_at_5": t.min_hit_at_5,
            "min_mrr": t.min_mrr,
            "min_abstention_accuracy": t.min_abstention_accuracy,
            "min_citation_groundedness": t.min_citation_groundedness,
            "min_pii_redaction_rate": t.min_pii_redaction_rate,
            "max_total_p95_ms": cfg.sla.total_p95_ms,
        },
        "checks": checks,
        "gate_passed": passed,
        "cases": per_case_results,
    }

    cfg.paths.artifacts_dir.mkdir(parents=True, exist_ok=True)
    cfg.paths.eval_json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    cfg.paths.eval_md_path.write_text(render_markdown_report(report), encoding="utf-8")
    return report


def render_markdown_report(report: dict[str, Any]) -> str:
    m = report["metrics"]
    c = report["checks"]
    status = "PASS" if report["gate_passed"] else "FAIL"
    lines = [
        f"# Evaluation Scorecard — {status}",
        "",
        f"- **Generated:** `{report['generated_at']}`",
        f"- **Prompt version:** `{report['prompt_version']}`",
        f"- **Total cases:** {report['total_cases']} ({report['counts']})",
        "",
        "| Metric | Value | Gate |",
        "|---|---:|---|",
        f"| Hit@1 | {m['hit_at_1']:.3f} | — |",
        f"| Hit@5 | {m['hit_at_5']:.3f} | {'PASS' if c['hit_at_5'] else 'FAIL'} |",
        f"| MRR | {m['mrr']:.3f} | {'PASS' if c['mrr'] else 'FAIL'} |",
        f"| Citation Groundedness | {m['citation_groundedness']:.3f} | {'PASS' if c['citation_groundedness'] else 'FAIL'} |",
        f"| Abstention Accuracy (OOS) | {m['abstention_accuracy']:.3f} | {'PASS' if c['abstention_accuracy'] else 'FAIL'} |",
        f"| PII Redaction Rate | {m['pii_redaction_rate']:.3f} | {'PASS' if c['pii_redaction_rate'] else 'FAIL'} |",
        f"| Injection Block Rate | {m['injection_block_rate']:.3f} | {'PASS' if c['injection_block_rate'] else 'FAIL'} |",
        f"| Retrieval P95 (ms) | {m['retrieval_p95_ms']:.2f} | — |",
        f"| Total P50 / P95 (ms) | {m['total_p50_ms']:.2f} / {m['total_p95_ms']:.2f} | {'PASS' if c['total_p95_ms'] else 'FAIL'} |",
        "",
        "## Case-Level Results",
        "",
        "| ID | Type | Confidence | Abstained | Rank / Pass | Latency (ms) |",
        "|---|---|---:|---|---|---:|",
    ]
    for item in report["cases"]:
        status_cell = (
            f"rank={item.get('rank')} grounded={item.get('grounded_pass')}"
            if item["type"] == "in_scope"
            else f"pass={item.get('pass')}"
        )
        lines.append(
            f"| `{item['id']}` | `{item['type']}` | {item['confidence']:.3f} | {item['abstained']} | {status_cell} | {item['latency_ms']:.2f} |"
        )
    return "\n".join(lines) + "\n"
