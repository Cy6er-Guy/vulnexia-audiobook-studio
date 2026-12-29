"""Client HTTPS for the versioned VULNEXIA AI Workspace API (stdlib only)."""
import json
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


class WorkspaceError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class WorkspaceClient:
    def __init__(self):
        try:
            self.url = os.getenv("WORKSPACE_API_URL", "").strip().rstrip("/")
            parsed = urllib.parse.urlsplit(self.url)
            if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                    or parsed.password is not None or parsed.path != "/api/v1"
                    or parsed.query or parsed.fragment):
                raise ValueError("Invalid API URL")
            token_file = os.getenv("WORKSPACE_TOKEN_FILE", "")
            self.token = (Path(token_file).read_text() if token_file else
                          os.getenv("WORKSPACE_API_KEY", "")).strip()
            if not self.token or any(c.isspace() for c in self.token):
                raise ValueError("Invalid API token")
            context = ssl.create_default_context(cafile=os.getenv("WORKSPACE_CA_FILE") or None)
            self.opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context), NoRedirect())
            self.timeout = max(5, min(900, int(os.getenv("WORKSPACE_TIMEOUT", "700"))))
        except (OSError, ValueError):
            raise WorkspaceError("workspace_config") from None
        self.conversation_id = None

    def request(self, route, payload=None):
        data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.url + route, data=data, headers={
            "Authorization": "Bearer " + self.token,
            "Content-Type": "application/json",
            "X-Vulnexia-Request": "1",
            "Accept": "application/json",
        })
        try:
            with self.opener.open(req, timeout=self.timeout) as response:
                body = response.read(131073)
            if len(body) > 131072:
                raise WorkspaceError("oversized")
            result = json.loads(body)
            if not isinstance(result, dict):
                raise ValueError("Invalid response")
            return result
        except urllib.error.HTTPError as error:
            status = error.code
            detail=""
            if status==502:
                try:
                    parsed=json.loads(error.read(8192))
                    if isinstance(parsed,dict) and isinstance(parsed.get("reply"),str): detail=parsed["reply"].casefold()
                except (OSError,ValueError,TypeError,AttributeError): pass
            error.close()
            code = ("workspace_auth" if status in (401, 403) else
                    "workspace_busy" if status in (409, 429, 503) else
                    "workspace_busy" if status == 502 and "occupé" in detail else
                    "workspace_config" if status == 502 and "[workspace_config]" in detail else
                    "workspace_transport" if status == 502 and "[workspace_transport]" in detail else
                    "workspace_unreachable" if status == 502 and "[workspace_ollama_unreachable]" in detail else
                    "workspace_access" if status == 502 and "[workspace_access]" in detail else
                    "workspace_selector" if status == 502 and "[workspace_selector]" in detail else
                    "workspace_response_missing" if status == 502 and "[workspace_response_missing]" in detail else
                    "workspace_engine_http" if status == 502 and "[workspace_engine_http]" in detail else
                    "workspace_engine_timeout" if status == 502 and "délai imparti" in detail else
                    "workspace_engine" if status == 502 else
                    "workspace_http")
            raise WorkspaceError(code) from None
        except urllib.error.URLError as error:
            reason = error.reason
            code = ("workspace_tls" if isinstance(reason, ssl.SSLError) else
                    "workspace_unreachable" if route == "/conversations" and isinstance(reason, ConnectionRefusedError) else
                    "workspace_transport")
            raise WorkspaceError(code) from None
        except ssl.SSLError:
            raise WorkspaceError("workspace_tls") from None
        except (TimeoutError, OSError):
            # A POST may already have reached the server; never replay an ambiguous request.
            raise WorkspaceError("workspace_transport") from None
        except (ValueError, UnicodeError) as error:
            if isinstance(error, WorkspaceError):
                raise
            raise WorkspaceError("workspace_http") from None

    def health(self):
        return self.request("/health")

    def ask(self, prompt):
        if len(prompt) > 4000:
            raise WorkspaceError("oversized")
        if self.conversation_id is None:
            result = self.request("/conversations", {"title": "Audiobook Studio — analyse", "project_id": None})
            ident = result.get("id")
            if type(ident) is not int or ident <= 0:
                raise WorkspaceError("workspace_http")
            self.conversation_id = ident
        result = self.request("/ask", {"conversation_id": self.conversation_id,
                                      "prompt": prompt, "file_ids": [], "history": False})
        meta = result.get("meta")
        if not isinstance(meta, dict) or meta.get("error"):
            raise WorkspaceError("workspace_engine")
        if meta.get("partial") or meta.get("context_truncated"):
            raise WorkspaceError("incomplete")
        reply = result.get("reply")
        if not isinstance(reply, str) or not reply.strip():
            raise WorkspaceError("invalid_json")
        return reply
