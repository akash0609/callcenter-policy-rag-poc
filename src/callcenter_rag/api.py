"""Zero-dependency HTTP REST API server exposing health, query, feedback, metrics, and eval endpoints.

For high-concurrency cloud deployments, wrap RAGService in FastAPI/Uvicorn (`pip install .[api]`)
with OIDC/JWT auth middleware and OpenTelemetry tracing.
"""

from __future__ import annotations

import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .schemas import FeedbackEvent, QueryRequest
from .service import RAGService
from .ui import DEMO_HTML


def _make_handler(service: RAGService) -> type[BaseHTTPRequestHandler]:
    class RAGRequestHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Structured JSONL audit logging handles request observability; suppress noisy stderr spam.
            return

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_html(self, status: int, html: str) -> None:
            body = html.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0:
                return {}
            if length > 1_000_000:
                raise ValueError("Payload too large")
            raw = self.rfile.read(length).decode("utf-8")
            return json.loads(raw)

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path in ("/", "/ui"):
                self._send_html(HTTPStatus.OK, DEMO_HTML)
            elif path == "/healthz":
                self._send_json(HTTPStatus.OK, {"status": "ok", "service": "callcenter-rag"})
            elif path == "/readyz":
                ready = len(service.retriever.chunks) > 0
                self._send_json(
                    HTTPStatus.OK if ready else HTTPStatus.SERVICE_UNAVAILABLE,
                    {"ready": ready, "chunks_loaded": len(service.retriever.chunks)},
                )
            elif path == "/v1/metrics":
                self._send_json(HTTPStatus.OK, service.metrics())
            elif path == "/v1/evals/latest":
                report_path = service.cfg.paths.eval_json_path
                if not report_path.exists():
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "No evaluation report found yet"})
                    return
                self._send_json(HTTPStatus.OK, json.loads(report_path.read_text(encoding="utf-8")))
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {path}"})

        def do_POST(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            try:
                body = self._read_json()
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Invalid JSON body: {exc}"})
                return

            if path == "/v1/query":
                query_text = str(body.get("query", "")).strip()
                if not query_text:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Field 'query' is required"})
                    return
                role = str(body.get("role") or self.headers.get("X-Agent-Role") or "general_agent")
                agent_id = str(body.get("agent_id") or self.headers.get("X-Agent-Id") or "anonymous")
                req = QueryRequest(
                    query=query_text,
                    role=role,
                    agent_id=agent_id,
                    top_k=body.get("top_k"),
                    include_live_assist=bool(body.get("include_live_assist", True)),
                    call_context=str(body.get("call_context", "")),
                )
                resp = service.query(req)
                self._send_json(HTTPStatus.OK, resp.to_dict())
            elif path == "/v1/feedback":
                trace_id = str(body.get("trace_id", "")).strip()
                if not trace_id:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Field 'trace_id' is required"})
                    return
                event = FeedbackEvent(
                    trace_id=trace_id,
                    rating=int(body.get("rating", 1)),
                    agent_id=str(body.get("agent_id", "anonymous")),
                    role=str(body.get("role", "general_agent")),
                    reason_tag=str(body.get("reason_tag", "other")),
                    corrected_answer=str(body.get("corrected_answer", "")),
                    chunk_ids=list(body.get("chunk_ids", [])),
                    note=str(body.get("note", "")),
                )
                self._send_json(HTTPStatus.CREATED, service.submit_feedback(event))
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {path}"})

    return RAGRequestHandler


def create_server(service: RAGService, host: str = "127.0.0.1", port: int = 8080) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), _make_handler(service))


def serve(service: RAGService, host: str = "127.0.0.1", port: int = 8080) -> None:
    server = create_server(service, host=host, port=port)
    print(f"callcenter-rag API listening on http://{host}:{port} (chunks={len(service.retriever.chunks)})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down cleanly.")
    finally:
        server.server_close()
