from __future__ import annotations

import argparse
import html
import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlparse

from .store import ObservabilityStore, default_observability_db_path


HTML_STYLE = """
body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 0; background: #f5f7fa; color: #111827; }
header { padding: 16px 20px; background: #111827; color: #f9fafb; }
main { padding: 16px 20px; }
.summary { display: grid; grid-template-columns: repeat(auto-fit,minmax(220px,1fr)); gap: 12px; margin-bottom: 16px; }
.card { background: #fff; border: 1px solid #e5e7eb; border-radius: 10px; padding: 12px; }
table { width: 100%; border-collapse: collapse; background: #fff; border: 1px solid #e5e7eb; }
th, td { text-align: left; vertical-align: top; padding: 8px; border-bottom: 1px solid #e5e7eb; font-size: 12px; }
th { background: #f9fafb; position: sticky; top: 0; }
code, pre { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11px; }
.muted { color: #6b7280; }
.ok { color: #047857; font-weight: 600; }
.error { color: #b91c1c; font-weight: 600; }
.warn { color: #b45309; font-weight: 600; }
form.filters { display:flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; align-items: flex-end; }
form.filters label { display:flex; flex-direction: column; gap: 4px; font-size: 12px; }
input, select { padding: 6px 8px; border: 1px solid #d1d5db; border-radius: 6px; font-size: 12px; min-width: 140px; }
button { padding: 7px 10px; border: 1px solid #111827; background: #111827; color: #fff; border-radius: 6px; font-size: 12px; cursor: pointer; }
details summary { cursor: pointer; }
"""


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Genesis Observability Dashboard (local)")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8791, help="Bind port (default: 8791)")
    parser.add_argument(
        "--db-path",
        default=default_observability_db_path(),
        help="SQLite path (default: ~/.genesis/core/observability.db or GENESIS_OBSERVABILITY_DB_PATH)",
    )
    return parser


class _DashboardHandler(BaseHTTPRequestHandler):
    store: ObservabilityStore

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/events":
            self._handle_api_events(parsed.query)
            return
        if parsed.path == "/api/summary":
            self._handle_api_summary()
            return
        if parsed.path == "/" or parsed.path == "/index.html":
            self._handle_index(parsed.query)
            return
        self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def log_message(self, fmt: str, *args: Any) -> None:
        # Avoid noisy request logging with potentially sensitive query strings.
        return

    def _handle_api_events(self, raw_query: str) -> None:
        query = parse_qs(raw_query)
        limit = _safe_int(query.get("limit", ["100"])[0], 100)
        include_full = query.get("full", ["0"])[0] in {"1", "true", "yes"}
        rows = self.store.query_events(
            limit=limit,
            source=_first(query, "source"),
            event_type=_first(query, "event_type"),
            status=_first(query, "status"),
            contains=_first(query, "contains"),
            include_full_text=include_full,
        )
        self._send_json({"events": rows, "count": len(rows)})

    def _handle_api_summary(self) -> None:
        self._send_json(self.store.summarize())

    def _handle_index(self, raw_query: str) -> None:
        query = parse_qs(raw_query)
        limit = _safe_int(query.get("limit", ["100"])[0], 100)
        source = _first(query, "source")
        event_type = _first(query, "event_type")
        status = _first(query, "status")
        contains = _first(query, "contains")
        include_full = query.get("full", ["0"])[0] in {"1", "true", "yes"}

        rows = self.store.query_events(
            limit=limit,
            source=source,
            event_type=event_type,
            status=status,
            contains=contains,
            include_full_text=include_full,
        )
        summary = self.store.summarize()
        html_body = render_dashboard_html(
            rows=rows,
            summary=summary,
            filters={
                "limit": limit,
                "source": source or "",
                "event_type": event_type or "",
                "status": status or "",
                "contains": contains or "",
                "full": "1" if include_full else "0",
            },
        )
        self._send_html(html_body)

    def _send_json(self, payload: Dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_html(self, body: str) -> None:
        raw = body.encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def render_dashboard_html(*, rows: list[dict[str, Any]], summary: dict[str, Any], filters: dict[str, Any]) -> str:
    breakdown_items = summary.get("breakdown") or []
    breakdown_html = "".join(
        f"<div class='card'><div><strong>{_h(item.get('source') or 'unknown')}</strong></div>"
        f"<div class='muted'>{_h(item.get('event_type') or '')}</div>"
        f"<div>Status: {_h(item.get('status') or '-')}</div>"
        f"<div>Count: {_h(item.get('c') or 0)}</div></div>"
        for item in breakdown_items[:8]
    )
    if not breakdown_html:
        breakdown_html = "<div class='card'>No events yet.</div>"

    row_html = "".join(_render_row(row, include_full=filters.get("full") == "1") for row in rows)
    if not row_html:
        row_html = "<tr><td colspan='10' class='muted'>No events found.</td></tr>"

    checked = "checked" if filters.get("full") == "1" else ""
    return f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>Genesis Observability Dashboard</title>
  <style>{HTML_STYLE}</style>
</head>
<body>
  <header>
    <h1 style="margin:0;font-size:18px;">Genesis Observability Dashboard</h1>
    <div class="muted" style="color:#d1d5db;">Local-only viewer for agent + LLM activity (redacted).</div>
  </header>
  <main>
    <div class="summary">
      <div class="card"><strong>Total events</strong><div style="font-size:24px;">{_h(summary.get("total_events", 0))}</div></div>
      {breakdown_html}
    </div>
    <form class="filters" method="get" action="/">
      <label>Limit<input type="number" min="1" max="500" name="limit" value="{_h(filters.get('limit', 100))}"></label>
      <label>Source<input type="text" name="source" value="{_h(filters.get('source',''))}" placeholder="llm_engine / dev_agent"></label>
      <label>Event Type<input type="text" name="event_type" value="{_h(filters.get('event_type',''))}" placeholder="llm_request_completed"></label>
      <label>Status<input type="text" name="status" value="{_h(filters.get('status',''))}" placeholder="ok/error/start"></label>
      <label>Contains<input type="text" name="contains" value="{_h(filters.get('contains',''))}" placeholder="search previews/errors"></label>
      <label><input type="checkbox" name="full" value="1" {checked}> Show stored raw text</label>
      <button type="submit">Apply Filters</button>
    </form>
    <table>
      <thead>
        <tr>
          <th>ID</th>
          <th>Timestamp</th>
          <th>Source/Event</th>
          <th>Status</th>
          <th>Provider/Model</th>
          <th>Agent/Stage</th>
          <th>Duration</th>
          <th>Correlation</th>
          <th>Prompt</th>
          <th>Response / Error</th>
        </tr>
      </thead>
      <tbody>{row_html}</tbody>
    </table>
    <p class="muted">API: <code>/api/events</code>, <code>/api/summary</code>. Raw text is only shown if it was captured at write time and <code>GENESIS_OBSERVABILITY_CAPTURE_RAW=1</code>.</p>
  </main>
</body>
</html>"""


def _render_row(row: Dict[str, Any], *, include_full: bool) -> str:
    status = str(row.get("status") or "")
    status_class = "ok" if status in {"ok", "success"} else ("error" if status in {"error", "failed"} else "warn")
    prompt_preview = row.get("prompt_preview") or ""
    response_preview = row.get("response_preview") or ""
    error_text = row.get("error_text") or ""
    prompt_full = row.get("prompt_text") if include_full else None
    response_full = row.get("response_text") if include_full else None
    prompt_cell = _render_text_cell(prompt_preview, prompt_full)
    response_cell = _render_text_cell(response_preview or error_text, response_full)
    if error_text and error_text != response_preview:
        response_cell += f"<div class='error'><code>{_h(error_text)}</code></div>"

    provider_model = f"{row.get('provider') or '-'} / {row.get('model') or '-'}"
    agent_stage = f"{row.get('agent') or '-'} / {row.get('stage') or '-'}"
    source_event = f"{row.get('source') or '-'} / {row.get('event_type') or '-'}"
    duration = row.get("duration_ms")
    duration_label = f"{duration} ms" if duration is not None else "-"
    correlation = row.get("correlation_id") or row.get("patch_id") or "-"
    if row.get("patch_id") and row.get("correlation_id"):
        correlation = f"{row.get('correlation_id')}<br><span class='muted'>patch={_h(row.get('patch_id'))}</span>"
    elif row.get("patch_id"):
        correlation = f"patch={_h(row.get('patch_id'))}"

    return (
        "<tr>"
        f"<td>{_h(row.get('id'))}</td>"
        f"<td><code>{_h(row.get('ts_utc'))}</code></td>"
        f"<td>{_h(source_event)}</td>"
        f"<td class='{status_class}'>{_h(status or '-')}</td>"
        f"<td>{_h(provider_model)}</td>"
        f"<td>{_h(agent_stage)}</td>"
        f"<td>{_h(duration_label)}</td>"
        f"<td><code>{correlation}</code></td>"
        f"<td>{prompt_cell}</td>"
        f"<td>{response_cell}</td>"
        "</tr>"
    )


def _render_text_cell(preview: Any, full: Optional[Any]) -> str:
    preview_text = str(preview or "")
    if not preview_text and not full:
        return "<span class='muted'>-</span>"
    if full:
        return (
            "<details>"
            f"<summary><code>{_h(preview_text[:200] + ('...' if len(preview_text) > 200 else ''))}</code></summary>"
            f"<pre>{_h(str(full))}</pre>"
            "</details>"
        )
    return f"<code>{_h(preview_text)}</code>"


def _h(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _safe_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _first(query: Dict[str, list[str]], key: str) -> Optional[str]:
    values = query.get(key)
    if not values:
        return None
    value = (values[0] or "").strip()
    return value or None


def main() -> int:
    args = build_arg_parser().parse_args()
    store = ObservabilityStore(db_path=args.db_path)
    handler_cls = type("GenesisObservabilityHandler", (_DashboardHandler,), {"store": store})
    server = ThreadingHTTPServer((args.host, args.port), handler_cls)
    print(f"Genesis Observability Dashboard listening on http://{args.host}:{args.port}")
    print(f"SQLite: {store.db_path}")
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\nShutting down dashboard...")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

