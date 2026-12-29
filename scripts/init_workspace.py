"""One-shot root bootstrap: private server keys and a separate read-only client bundle."""
import os
import secrets
import subprocess
import tempfile
from pathlib import Path


def owned(path, mode, uid, gid):
    os.chown(path, uid, gid)
    path.chmod(mode)


def write_atomic(path, data, mode, uid, gid):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            owned(temp, mode, uid, gid)
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def initialize(root, uid=10001, gid=10001):
    root = Path(root)
    data, certs, private, client = (root / name for name in ("data", "certs", "secrets", "client"))
    for directory in (data, certs, private, client):
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        owned(directory, 0o700, uid, gid)
    for name, length in (("admin_password", 18), ("api_token", 32)):
        path = private / name
        if not path.exists():
            write_atomic(path, (secrets.token_hex(length) + "\n").encode(), 0o600, uid, gid)
        if not path.read_text().strip():
            raise RuntimeError(f"Empty Workspace secret: {name}")
        owned(path, 0o600, uid, gid)

    cert, key = certs / "cert.pem", certs / "key.pem"
    if not cert.exists() and not key.exists():
        with tempfile.TemporaryDirectory(dir=certs) as td:
            td = Path(td)
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:3072", "-sha256",
                            "-nodes", "-days", "825", "-keyout", str(td / "key.pem"),
                            "-out", str(td / "cert.pem"), "-subj", "/CN=workspace",
                            "-addext", "subjectAltName=DNS:workspace,DNS:localhost,IP:127.0.0.1",
                            "-addext", "basicConstraints=critical,CA:TRUE"],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            write_atomic(key, (td / "key.pem").read_bytes(), 0o600, uid, gid)
            write_atomic(cert, (td / "cert.pem").read_bytes(), 0o644, uid, gid)
    if not cert.is_file() or not key.is_file():
        raise RuntimeError("Incomplete Workspace TLS pair; restore both files or rotate both.")
    owned(key, 0o600, uid, gid)
    owned(cert, 0o644, uid, gid)
    subprocess.run(["openssl", "verify", "-CAfile", str(cert), "-verify_hostname", "workspace", str(cert)],
                   check=True, stdout=subprocess.DEVNULL)
    # Copy only the trusted certificate and API token; never the admin password or private key.
    write_atomic(client / "ca.pem", cert.read_bytes(), 0o644, uid, gid)
    write_atomic(client / "api_token", (private / "api_token").read_bytes(), 0o400, uid, gid)


if __name__ == "__main__":
    initialize("/workspace")
    print("Workspace bootstrap ready (credentials are persisted, not logged).")
