#!/usr/bin/env python3
"""Loopback UI fallback using the very same MCP tools and persistent store."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from server import Server
from store import Store


def make_http_server(port=0, data_dir=None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass  # Task data must not be copied to HTTP logs.

        def _origin(self):
            return "http://" + self.headers.get("Host", "")

        def _valid_host(self):
            return self.headers.get("Host") in {
                "127.0.0.1:%d" % self.server.server_port,
                "localhost:%d" % self.server.server_port,
            }

        def _send(self, status, payload, content_type="application/json; charset=utf-8"):
            data = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'self'")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if not self._valid_host():
                return self._send(403, {"error": "Unrecognized host"})
            path = urlsplit(self.path).path
            if path == "/api/health":
                return self._send(200, {"service": "task-trace", "version": "0.1.0"})
            if path in ("/", "/index.html"):
                return self._send(200, (Path(__file__).parent / "public/app.html").read_bytes(), "text/html; charset=utf-8")
            self._send(404, {"error": "Not found"})

        def do_POST(self):
            if not self._valid_host() or self.headers.get("Origin") != self._origin():
                return self._send(403, {"error": "Same-origin requests only"})
            if urlsplit(self.path).path != "/api/call":
                return self._send(404, {"error": "Not found"})
            if self.headers.get_content_type() != "application/json":
                return self._send(415, {"error": "JSON required"})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if size < 1 or size > 1024 * 1024:
                    return self._send(413, {"error": "Invalid request size"})
                request = json.loads(self.rfile.read(size))
                if not isinstance(request, dict) or not isinstance(request.get("name"), str):
                    return self._send(400, {"error": "Expected name and arguments"})
                result = Server(store=Store(data_dir)).call_tool(request["name"], request.get("arguments", {}))
                return self._send(200, result)
            except (ValueError, UnicodeDecodeError):
                return self._send(400, {"error": "Invalid JSON request"})
            except Exception:
                return self._send(500, {"error": "Local service failed; task data was not returned"})

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--data-dir")
    parser.add_argument("--write-info", type=Path)
    args = parser.parse_args()
    httpd = make_http_server(args.port, args.data_dir)
    info = {"service": "task-trace", "url": "http://127.0.0.1:%d" % httpd.server_port}
    if args.write_info:
        args.write_info.parent.mkdir(parents=True, exist_ok=True)
        args.write_info.write_text(json.dumps(info), encoding="utf-8")
    print(json.dumps(info), flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
