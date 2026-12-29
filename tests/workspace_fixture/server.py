"""Public CI-only TLS health double, no browser/Google; never used by start.sh."""
import json
import os
import ssl
import hmac
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = Path(os.environ["APP_API_TOKEN_FILE"]).read_text().strip()

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/api/v1/health":
            self.send_error(404)
            return
        if not hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer "+TOKEN):
            self.send_error(401)
            return
        data = json.dumps({"status": "ok", "api_version": "1", "fixture": True}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

with ThreadingHTTPServer(("0.0.0.0", int(os.environ["PORT"])), Handler) as server:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain("/app/certs/cert.pem", "/app/certs/key.pem")
    server.socket = context.wrap_socket(server.socket, server_side=True)
    server.serve_forever()
