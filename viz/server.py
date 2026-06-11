"""Local API + static server for netting visualization."""

from __future__ import annotations

import argparse
import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .data import NettingStore
from .macro import MacroAggregator

STATIC_DIR = Path(__file__).resolve().parent / "static"
store = NettingStore()
macro = MacroAggregator()


def _json_response(handler: BaseHTTPRequestHandler, payload, status: int = 200):
    body = json.dumps(payload, default=str).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.end_headers()
    handler.wfile.write(body)


def _file_response(handler: BaseHTTPRequestHandler, path: Path):
    if not path.exists() or not path.is_file():
        handler.send_error(404)
        return
    data = path.read_bytes()
    ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
    handler.send_response(200)
    handler.send_header("Content-Type", ctype)
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


class VizHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        try:
            if path == "/api/meta":
                return _json_response(self, store.meta())
            if path == "/api/macro/monthly":
                start = (qs.get("start") or [None])[0]
                end = (qs.get("end") or [None])[0]
                planner = (qs.get("planner") or [None])[0]
                material = (qs.get("material") or [None])[0]
                if material:
                    material = str(material).strip() or None
                return _json_response(
                    self,
                    {
                        "recovery": macro.monthly_recovery(
                            start=start, end=end, planner=planner, material=material
                        ),
                        "orders": macro.monthly_orders(start=start, end=end, material=material),
                    },
                )
            if path == "/api/orders/search":
                q = (qs.get("q") or [""])[0]
                limit = int((qs.get("limit") or ["25"])[0])
                return _json_response(self, {"results": store.search_orders(q, limit=limit)})
            if path.startswith("/api/order/"):
                parts = path.strip("/").split("/")
                if len(parts) == 3 and parts[2] not in ("lines", "chain", "timeline", "verdict"):
                    order_id = parts[2]
                    return _json_response(
                        self,
                        {
                            "verdict": store.order_verdict(order_id),
                            "lines": store.order_lines(order_id),
                            "timeline": store.timeline(order_id),
                            "chain": store.peg_chain(order_id),
                        },
                    )
                if len(parts) == 4:
                    order_id = parts[2]
                    action = parts[3]
                    material = (qs.get("material") or [None])[0]
                    if action == "verdict":
                        return _json_response(self, store.order_verdict(order_id) or {})
                    if action == "lines":
                        return _json_response(
                            self,
                            {"lines": store.order_lines(order_id, material=material)},
                        )
                    if action == "timeline":
                        return _json_response(self, {"bars": store.timeline(order_id)})
                    if action == "chain":
                        return _json_response(self, store.peg_chain(order_id, material=material))
            if path.startswith("/api/material/"):
                material = path.split("/api/material/", 1)[1]
                limit = int((qs.get("limit") or ["200"])[0])
                return _json_response(self, {"lines": store.material_lines(material, limit=limit)})

            if path.startswith("/api/"):
                return _json_response(
                    self,
                    {
                        "error": f"Unknown API route: {path}",
                        "hint": "Restart the viz server: python -m viz",
                    },
                    status=404,
                )

            if path in ("", "/"):
                return _file_response(self, STATIC_DIR / "index.html")
            static_path = STATIC_DIR / path.lstrip("/")
            if static_path.resolve().is_relative_to(STATIC_DIR.resolve()):
                return _file_response(self, static_path)
            self.send_error(404)
        except FileNotFoundError as exc:
            _json_response(self, {"error": str(exc)}, status=404)
        except Exception as exc:
            _json_response(self, {"error": str(exc)}, status=500)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Crabwalk netting visualization server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    args = parser.parse_args(argv)

    httpd = ThreadingHTTPServer((args.host, args.port), VizHandler)
    print(f"Crabwalk viz: http://{args.host}:{args.port}")
    print(f"  Lines: {store.lines_path}")
    print(f"  Orders: {store.orders_path}")
    httpd.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
