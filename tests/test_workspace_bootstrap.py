import os
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from app.providers.workspace import WorkspaceClient, WorkspaceError
import ssl
import stat
import tempfile
import unittest
from pathlib import Path
from scripts.init_workspace import initialize

class WorkspaceBootstrapTests(unittest.TestCase):
    def test_persistent_credentials_and_isolated_client(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            initialize(root, os.getuid(), os.getgid())
            first = (root / "secrets/api_token").read_bytes()
            cert = (root / "certs/cert.pem").read_bytes()
            password = (root / "secrets/admin_password").read_bytes()
            self.assertEqual((root / "client/api_token").read_bytes(), first)
            self.assertEqual((root / "client/ca.pem").read_bytes(), cert)
            self.assertEqual({p.name for p in (root / "client").iterdir()}, {"ca.pem", "api_token"})
            self.assertEqual(stat.S_IMODE((root / "client/api_token").stat().st_mode), 0o400)
            self.assertEqual(stat.S_IMODE((root / "certs/key.pem").stat().st_mode), 0o600)
            ctx = ssl.create_default_context(cafile=str(root / "client/ca.pem"))
            self.assertTrue(ctx.check_hostname)
            initialize(root, os.getuid(), os.getgid())
            self.assertEqual((root / "secrets/api_token").read_bytes(), first)
            self.assertEqual((root / "certs/cert.pem").read_bytes(), cert)
            self.assertEqual((root / "secrets/admin_password").read_bytes(), password)

    def test_https_client_health_and_hostname(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            initialize(root, os.getuid(), os.getgid())
            token = (root / "secrets/api_token").read_text().strip()
            class Handler(BaseHTTPRequestHandler):
                def do_GET(self):
                    if self.path != "/api/v1/health" or self.headers.get("Authorization") != "Bearer " + token:
                        self.send_error(401)
                        return
                    body = json.dumps({"status": "ok", "api_version": "1"}).encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                def log_message(self, *args):
                    pass
            with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                context.load_cert_chain(root / "certs/cert.pem", root / "certs/key.pem")
                server.socket = context.wrap_socket(server.socket, server_side=True)
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    env = {"WORKSPACE_API_URL": f"https://127.0.0.1:{server.server_port}/api/v1",
                           "WORKSPACE_TOKEN_FILE": str(root / "client/api_token"),
                           "WORKSPACE_CA_FILE": str(root / "client/ca.pem")}
                    with patch.dict(os.environ, env):
                        self.assertEqual(WorkspaceClient().health()["status"], "ok")
                    # An unrelated trust store must not be accepted.
                    with patch.dict(os.environ, dict(env, WORKSPACE_CA_FILE="")):
                        with self.assertRaises(WorkspaceError) as error:
                            WorkspaceClient().health()
                        self.assertEqual(error.exception.code, "workspace_tls")
                finally:
                    server.shutdown()
                    worker.join()
