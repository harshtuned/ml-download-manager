#!/usr/bin/env python3
"""
Local server for the ML Download Organizer dashboard and guide.
Standard library only; the routing logic lives in app/api.py.

    python launch_ui.py              # opens http://localhost:8080/dashboard.html
    python launch_ui.py --no-browser

Security: the dashboard can move files, so the server only listens on
127.0.0.1, rejects requests whose Host header isn't localhost (DNS rebinding),
and only accepts JSON POSTs, which a foreign web page cannot send to us
without a CORS preflight that we never approve.
"""

import http.server
import json
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

BASE_DIR = Path(__file__).resolve().parent
UI_DIR = BASE_DIR / "ui"
sys.path.insert(0, str(BASE_DIR))

from app import api  # noqa: E402  (needs sys.path above)

HOST = "127.0.0.1"
PORT = 8080
ALLOWED_HOSTS = {f"localhost:{PORT}", f"127.0.0.1:{PORT}", f"[::1]:{PORT}", "localhost", "127.0.0.1"}
MAX_BODY = 64 * 1024

GET_ROUTES = {
    "/api/status":   lambda q: api.status(),
    "/api/history":  lambda q: api.history(q.get("limit", 100), q.get("status"), q.get("q")),
    "/api/review":   lambda q: api.review_queue(),
    "/api/stats":    lambda q: api.stats(),
    "/api/folders":  lambda q: api.folders(q.get("q", ""), q.get("limit", 50)),
    "/api/settings": lambda q: api.settings(),
    "/api/config":   lambda q: api.settings(),      # kept for older UI code
}

POST_ROUTES = {
    "/api/undo":      api.undo,
    "/api/undo-last": lambda body: api.undo_last(),
    "/api/correct":   api.correct,
    "/api/accept":    api.accept,
    "/api/reveal":    api.reveal,
    "/api/reindex":   lambda body: api.reindex(),
    "/api/settings":  api.save_settings,
}


class OrganizerUIHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(UI_DIR), **kwargs)

    def log_message(self, fmt, *args):
        # The dashboard polls every few seconds; only log API calls that change things.
        if self.command == "POST":
            super().log_message(fmt, *args)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def _send_json(self, code, payload):
        data = json.dumps(payload, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _host_ok(self):
        host = self.headers.get("Host", "").split(":")[0].lower()
        if host in {"localhost", "127.0.0.1", "::1", ""}:
            return True
        if self.headers.get("Host", "") in ALLOWED_HOSTS:
            return True
        self._send_json(403, {"error": f"forbidden host: {self.headers.get('Host')}"})
        return False

    def _run(self, fn, *args):
        try:
            self._send_json(200, fn(*args))
        except api.BadRequest as e:
            self._send_json(400, {"error": str(e)})
        except Exception as e:
            traceback.print_exc()
            self._send_json(500, {"error": f"{type(e).__name__}: {e}"})

    def do_GET(self):
        if not self._host_ok():
            return
        url = urlsplit(self.path)
        if url.path == "/":
            self.send_response(302)
            self.send_header("Location", "/dashboard.html")
            self.end_headers()
            return
        route = GET_ROUTES.get(url.path)
        if route:
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            self._run(route, q)
            return
        if url.path.startswith("/api/") or ".bak" in url.path.lower():
            self._send_json(404, {"error": "not found"})
            return
        super().do_GET()

    def do_POST(self):
        if not self._host_ok():
            return
        route = POST_ROUTES.get(urlsplit(self.path).path)
        if not route:
            self._send_json(404, {"error": "unknown endpoint"})
            return
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            self._send_json(415, {"error": "expected application/json"})
            return
        origin = self.headers.get("Origin")
        if origin and urlsplit(origin).netloc not in ALLOWED_HOSTS:
            self._send_json(403, {"error": "forbidden origin"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0:
            # read(-1) would block until the client closes the connection.
            self._send_json(400, {"error": "invalid Content-Length"})
            return
        if length > MAX_BODY:
            self._send_json(413, {"error": "request too large"})
            return
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            self._send_json(400, {"error": "invalid JSON"})
            return
        if not isinstance(body, dict):
            self._send_json(400, {"error": "expected a JSON object"})
            return
        self._run(route, body)


def start_server():
    # Threaded: a correction loads the embedding model (seconds) and a
    # re-index runs in the background; status polling must keep answering.
    http.server.ThreadingHTTPServer.allow_reuse_address = True
    with http.server.ThreadingHTTPServer((HOST, PORT), OrganizerUIHandler) as httpd:
        print("\n" + "=" * 60)
        print("  ML Download Organizer - Dashboard")
        print(f"  Dashboard: http://localhost:{PORT}/dashboard.html")
        print(f"  Guide:     http://localhost:{PORT}/index.html")
        print("  Press Ctrl+C to stop the server")
        print("=" * 60 + "\n")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nShutting down server...")


def main():
    if not UI_DIR.exists():
        print(f"Error: UI directory not found at {UI_DIR}")
        sys.exit(1)

    if "--no-browser" not in sys.argv:
        def open_browser():
            time.sleep(0.8)
            webbrowser.open(f"http://localhost:{PORT}/dashboard.html")
        threading.Thread(target=open_browser, daemon=True).start()
    start_server()


if __name__ == "__main__":
    main()
