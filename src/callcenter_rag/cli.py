"""Unified CLI entrypoint: ingest, query, feedback, eval, metrics, and serve."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .api import serve
from .config import load_config
from .evals import run_evaluation
from .ingestion import run_ingestion
from .schemas import FeedbackEvent, QueryRequest
from .service import RAGService


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="callcenter-rag", description="Production-structured banking RAG CLI")
    parser.add_argument("--config", type=Path, default=None, help="Path to config JSON (default: configs/default.json)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ing = sub.add_parser("ingest", help="Run provenance-tracked ingestion and build hybrid corpus index")
    p_ing.add_argument("--source-mode", choices=["auto", "index", "pdf"], default="auto")
    p_ing.add_argument("--input-index", type=Path, default=None, help="Existing legacy index.json path for zero-download mode")

    p_q = sub.add_parser("query", help="Run a single query through the full production pipeline")
    p_q.add_argument("text", help="Natural-language policy question")
    p_q.add_argument("--role", default="general_agent")
    p_q.add_argument("--agent-id", default="cli-agent")
    p_q.add_argument("--json", action="store_true", help="Print full JSON response")

    p_fb = sub.add_parser("feedback", help="Record HITL feedback for a trace ID")
    p_fb.add_argument("--trace-id", required=True)
    p_fb.add_argument("--rating", type=int, choices=[-1, 1], required=True)
    p_fb.add_argument("--reason", default="helpful")
    p_fb.add_argument("--chunk-id", action="append", default=[])
    p_fb.add_argument("--note", default="")
    p_fb.add_argument("--correction", default="")

    p_ev = sub.add_parser("eval", help="Run offline evaluation harness and write scorecard")
    p_ev.add_argument("--dataset", type=Path, default=None)
    p_ev.add_argument("--fail-on-regression", action="store_true")

    sub.add_parser("metrics", help="Show audit log and HITL feedback metrics")

    p_srv = sub.add_parser("serve", help="Start REST API server (/healthz, /readyz, /v1/query, /v1/feedback, /v1/metrics)")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8080)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    cfg = load_config(args.config)

    if args.command == "ingest":
        input_idx = args.input_index or cfg.paths.fallback_index_json
        report = run_ingestion(
            source_mode=args.source_mode,
            pdf_dir=cfg.paths.pdf_dir,
            input_index_path=input_idx,
            output_dir=cfg.paths.artifacts_dir,
            cfg=cfg.ingestion,
        )
        print(json.dumps(report, indent=2))
        return 0

    if args.command == "eval":
        report = run_evaluation(cfg, golden_path=args.dataset)
        print(
            json.dumps(
                {
                    "gate_passed": report["gate_passed"],
                    "metrics": report["metrics"],
                    "checks": report["checks"],
                    "report_md": str(cfg.paths.eval_md_path),
                },
                indent=2,
            )
        )
        if args.fail_on_regression and not report["gate_passed"]:
            return 1
        return 0

    service = RAGService(cfg)

    if args.command == "query":
        resp = service.query(QueryRequest(query=args.text, role=args.role, agent_id=args.agent_id))
        if args.json:
            print(json.dumps(resp.to_dict(), indent=2))
        else:
            print(f"trace_id:   {resp.trace_id}")
            print(f"provider:   {resp.provider} (prompt={resp.prompt_version})")
            print(f"confidence: {resp.confidence:.3f} | abstained={resp.abstained} | latency={resp.total_latency_ms:.2f}ms")
            if resp.pii_redacted_counts:
                print(f"pii_redacted: {resp.pii_redacted_counts}")
            print("\nANSWER:")
            print(resp.answer)
            print("\nCITATIONS:")
            for c in resp.citations:
                print(f"  [{c['ref']}] {c['title']} (p. {c['page']}, {c['category']}, {c['version_tag']}) score={c['score']}")
            if resp.suggested_prompts:
                print("\nLIVE-ASSIST PROMPTS:")
                for p in resp.suggested_prompts:
                    print(f"  - {p}")
        return 0

    if args.command == "feedback":
        result = service.submit_feedback(
            FeedbackEvent(
                trace_id=args.trace_id,
                rating=args.rating,
                reason_tag=args.reason,
                chunk_ids=args.chunk_id,
                note=args.note,
                corrected_answer=args.correction,
            )
        )
        print(json.dumps(result, indent=2))
        return 0

    if args.command == "metrics":
        print(json.dumps(service.metrics(), indent=2))
        return 0

    if args.command == "serve":
        serve(service, host=args.host, port=args.port)
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
