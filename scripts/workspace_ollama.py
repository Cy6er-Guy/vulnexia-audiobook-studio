"""Text-only Ollama adapter staged inside the authenticated Workspace service."""
import json
import os
import re
import urllib.error
import urllib.request

# Fixed Docker DNS name; never accept an arbitrary URL or use proxy/redirects.
URL = "http://workspace-ollama:11434/api/generate"
MAX_REPLY = 256 * 1024


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def generate_ollama(prompt, error):
    """Match the Workspace engine contract: (answer, partial). No Google fallback."""
    try:
        model = os.getenv("WORKSPACE_OLLAMA_MODEL", "qwen2.5:7b")
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}", model):
            raise ValueError("model")
        threads = int(os.getenv("WORKSPACE_OLLAMA_THREADS", "4"))
        timeout = int(os.getenv("WORKSPACE_OLLAMA_TIMEOUT", "600"))
        if not 1 <= threads <= 32 or not 30 <= timeout <= 650:
            raise ValueError("limits")
    except ValueError:
        raise error("Configuration Ollama invalide. [workspace_config]") from None
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 12000:
        raise error("Requête Ollama invalide ou trop volumineuse. [workspace_config]")
    body = {
        "model": model, "prompt": prompt, "stream": False, "keep_alive": "5m",
        "options": {"num_ctx": 8192, "num_predict": 2048, "num_thread": threads,
                    "num_gpu": 0, "temperature": 0.4},
    }
    request = urllib.request.Request(URL, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                     headers={"Content-Type": "application/json", "Accept": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(MAX_REPLY + 1)
    except urllib.error.HTTPError as exc:
        status = exc.code
        exc.close()
        if status == 404:
            raise error("Modèle Ollama absent ou endpoint invalide. [workspace_config]") from None
        if status in (429, 503):
            raise error("Moteur Ollama occupé. [workspace_busy]") from None
        raise error("Erreur HTTP du moteur Ollama. [workspace_engine_http]") from None
    except urllib.error.URLError as exc:
        # The request may have been accepted: never replay automatically here.
        if isinstance(exc.reason, ConnectionRefusedError):
            raise error("Ollama indisponible avant traitement. [workspace_ollama_unreachable]") from None
        raise error("Transport Ollama interrompu. [workspace_transport]") from None
    except (TimeoutError, OSError):
        raise error("Transport Ollama interrompu ou délai dépassé. [workspace_transport]") from None
    if len(raw) > MAX_REPLY:
        raise error("Réponse Ollama trop volumineuse. [workspace_engine_http]")
    try:
        result = json.loads(raw)
        answer = result.get("response")
        if (result.get("error") or result.get("done") is not True
                or result.get("done_reason") not in {"stop", "length"}
                or not isinstance(answer, str) or not answer.strip()):
            raise ValueError("incomplete")
        return answer.strip(), result["done_reason"] == "length"
    except (ValueError, TypeError, AttributeError):
        raise error("Réponse Ollama non conforme. [workspace_engine_http]") from None
