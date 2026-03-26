"""
Alfred Server
-------------
Runs on Render.com as the middleman between Alfred (iPhone) and the PC agent.
Stores pending commands and delivers responses back to Alfred.
"""

import os
import json
import uuid
import time
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

# ── Config ────────────────────────────────────────────────────────────────────
ALFRED_SECRET = os.environ.get("ALFRED_SECRET", "change-me-to-something-secret")
PORT = int(os.environ.get("PORT", 8080))

# ── In-memory store ───────────────────────────────────────────────────────────
pending_commands = []   # Commands waiting for PC agent
completed_results = {}  # Results keyed by command ID
MAX_AGE = 60            # Seconds before a result expires

# ── Helpers ───────────────────────────────────────────────────────────────────

def json_response(handler, data: dict, status: int = 200):
    body = json.dumps(data).encode()
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", len(body))
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("Access-Control-Allow-Headers", "Content-Type, x-alfred-secret, x-alfred-token")
    handler.end_headers()
    handler.wfile.write(body)


def read_body(handler) -> dict:
    length = int(handler.headers.get("Content-Length", 0))
    if length == 0:
        return {}
    return json.loads(handler.rfile.read(length).decode())


def check_secret(handler) -> bool:
    return handler.headers.get("x-alfred-secret") == ALFRED_SECRET


def check_token(handler) -> bool:
    # Alfred PWA uses x-alfred-token for commands
    return handler.headers.get("x-alfred-token") == ALFRED_SECRET


def cleanup_old_results():
    now = time.time()
    expired = [k for k, v in completed_results.items() if now - v["timestamp"] > MAX_AGE]
    for k in expired:
        del completed_results[k]


# ── Request Handler ───────────────────────────────────────────────────────────

class AlfredHandler(BaseHTTPRequestHandler):

    def log_message(self, format, *args):
        pass  # Suppress default logging noise

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, x-alfred-secret, x-alfred-token")
        self.end_headers()

    def do_GET(self):
        path = urlparse(self.path).path

        # Health check
        if path == "/ping":
            json_response(self, {"status": "online", "agent": "Alfred Server"})

        # PC Agent polls this for pending commands
        elif path == "/commands/pending":
            if not check_secret(self):
                json_response(self, {"error": "Unauthorized"}, 401)
                return
            cmds = pending_commands.copy()
            pending_commands.clear()
            json_response(self, {"commands": cmds})

        # Alfred PWA polls this for a result
        elif path.startswith("/commands/result/"):
            cmd_id = path.split("/")[-1]
            cleanup_old_results()
            if cmd_id in completed_results:
                json_response(self, {"done": True, "response": completed_results[cmd_id]["text"]})
                del completed_results[cmd_id]
            else:
                json_response(self, {"done": False})

        else:
            json_response(self, {"error": "Not found"}, 404)

    def do_POST(self):
        path = urlparse(self.path).path

        # Alfred PWA sends a command to the PC
        if path == "/commands/send":
            if not check_token(self):
                json_response(self, {"error": "Unauthorized"}, 401)
                return
            body = read_body(self)
            cmd_id = str(uuid.uuid4())
            pending_commands.append({
                "id": cmd_id,
                "action": body.get("action", ""),
                "payload": body.get("payload", ""),
            })
            json_response(self, {"id": cmd_id, "queued": True})

        # PC Agent sends back a result
        elif path == "/commands/respond":
            if not check_secret(self):
                json_response(self, {"error": "Unauthorized"}, 401)
                return
            body = read_body(self)
            cmd_id = body.get("id")
            if cmd_id:
                completed_results[cmd_id] = {
                    "text": body.get("response", ""),
                    "timestamp": time.time(),
                }
            json_response(self, {"received": True})

        else:
            json_response(self, {"error": "Not found"}, 404)


# ── Main ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print(f"\n🎩 Alfred Server running on port {PORT}")
    print(f"   Secret: {'set ✅' if ALFRED_SECRET != 'change-me-to-something-secret' else 'NOT SET ⚠️'}\n")
    server = HTTPServer(("0.0.0.0", PORT), AlfredHandler)
    server.serve_forever()
