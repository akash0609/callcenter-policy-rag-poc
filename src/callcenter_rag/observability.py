"""Structured JSONL audit logging and latency metrics aggregation."""

from __future__ import annotations

import json
import math
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def new_trace_id() -> str:
    return uuid.uuid4().hex[:16]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (len(ordered) - 1) * (p / 100.0)
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return round(ordered[lo], 2)
    return round(ordered[lo] + (ordered[hi] - ordered[lo]) * (idx - lo), 2)


class AuditLogger:
    """Append-only structured JSONL audit log suitable for SIEM/log-shipper ingestion."""

    def __init__(self, log_path: Path) -> None:
        self.log_path = log_path
        self._lock = threading.Lock()
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def log_trace(self, record: dict[str, Any]) -> None:
        enriched = {"timestamp": utc_now_iso(), **record}
        line = json.dumps(enriched, ensure_ascii=False)
        with self._lock:
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")

    def read_traces(self, limit: int = 500) -> list[dict[str, Any]]:
        if not self.log_path.exists():
            return []
        lines = self.log_path.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines[-limit:] if line.strip()]

    def summary_metrics(self) -> dict[str, Any]:
        traces = self.read_traces(limit=5000)
        if not traces:
            return {
                "total_queries": 0,
                "abstention_rate": 0.0,
                "injection_flagged_count": 0,
                "pii_redacted_queries": 0,
                "latency_p50_ms": 0.0,
                "latency_p95_ms": 0.0,
                "avg_confidence": 0.0,
            }
        latencies = [float(t.get("total_latency_ms", 0.0)) for t in traces]
        confidences = [float(t.get("confidence", 0.0)) for t in traces]
        abstained = sum(1 for t in traces if t.get("abstained"))
        flagged = sum(1 for t in traces if t.get("injection_flagged"))
        pii_queries = sum(1 for t in traces if t.get("pii_redacted_counts"))
        return {
            "total_queries": len(traces),
            "abstention_rate": round(abstained / len(traces), 3),
            "injection_flagged_count": flagged,
            "pii_redacted_queries": pii_queries,
            "latency_p50_ms": percentile(latencies, 50),
            "latency_p95_ms": percentile(latencies, 95),
            "avg_confidence": round(sum(confidences) / len(confidences), 3),
        }
