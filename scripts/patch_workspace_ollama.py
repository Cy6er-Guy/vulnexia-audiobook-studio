"""Integrate text-only Ollama into the staged private Workspace, not upstream."""
from pathlib import Path
import sys

MARK = "# VULNEXIA_STUDIO_LOCAL_ENGINE_V1"


def replace_once(text, old, new, marker):
    if marker in text:
        if new not in text:
            raise ValueError("Patch Ollama incomplet ou modifié.")
        return text
    if text.count(old) != 1:
        raise ValueError("Version Workspace incompatible avec le moteur Ollama.")
    return text.replace(old, new)


def patch(root):
    root = Path(root)
    engine = root / "engine.py"
    server = root / "server.py"
    docker = root / "Dockerfile"
    old = "def invoke(prompt):"
    new = '''def invoke(prompt):
    # VULNEXIA_STUDIO_LOCAL_ENGINE_V1
    selected = os.getenv("WORKSPACE_ENGINE", "google_ai")
    if selected == "ollama":
        from workspace_ollama import generate_ollama
        return generate_ollama(prompt, EngineError)
    if selected != "google_ai":
        raise EngineError("Moteur Workspace inconnu. [workspace_config]")'''
    e = replace_once(engine.read_text(), old, new, MARK)
    old = "'engine':'google_ai_search_cli'"
    new = "'engine':{'ollama':'ollama','google_ai':'google_ai_search_cli'}.get(os.getenv('WORKSPACE_ENGINE','google_ai'),'invalid')"
    s = replace_once(server.read_text(), old, new, new)
    old = "COPY server.py extract.py engine.py links.py openapi.json ./"
    new = old + "\nCOPY workspace_ollama.py ./"
    d = replace_once(docker.read_text(), old, new, "COPY workspace_ollama.py ./")
    compile(e, str(engine), "exec")
    compile(s, str(server), "exec")
    engine.write_text(e)
    server.write_text(s)
    docker.write_text(d)


if __name__ == "__main__":
    patch(sys.argv[1])
