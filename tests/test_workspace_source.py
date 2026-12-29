"""Prove the local context only carries the required files, not private runtime material."""
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "prepare_workspace.sh"
FILES = ["Dockerfile","server.py","extract.py","engine.py","links.py","openapi.json",
         "scripts/patch_camoufox.py","scripts/patch_cli.py",
         "public/index.html","public/app.js","public/style.css"]

class WorkspaceSourceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.studio = self.root / "AUDIO/studio"
        self.source = self.root / "AI_local/Vulnexia-AI-Workspace-main"
        (self.studio / "scripts").mkdir(parents=True)
        shutil.copyfile(SCRIPT, self.studio / "scripts/prepare_workspace.sh")
        shutil.copyfile(SCRIPT.with_name("patch_workspace_context.py"), self.studio / "scripts/patch_workspace_context.py")
        for name in ("patch_workspace_ollama.py","workspace_ollama.py"):
            shutil.copyfile(SCRIPT.with_name(name), self.studio / "scripts" / name)
        for filename in FILES:
            p = self.source / filename
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("test build input")
        from scripts.patch_workspace_context import ENGINE_OLD
        (self.source / "engine.py").write_text("import os\ndef invoke(prompt):\n    if True:\n"+ENGINE_OLD+"\n")
        (self.source / "server.py").write_text("import os\ndef health():\n    return {'engine':'google_ai_search_cli'}\n")
        (self.source / "Dockerfile").write_text("COPY server.py extract.py engine.py links.py openapi.json ./\n")
        (self.source / "scripts/patch_cli.py").write_text("from pathlib import Path\np=Path('/app/cli/gai.js')\np.write_text('previousMarkdown')\n")
        for filename in ["secrets/api_token", "certs/key.pem", ".env", "data/db.sqlite", ".git/config"]:
            p = self.source / filename
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("do not copy")

    def invoke(self, *args):
        env = dict(os.environ)
        env.pop("WORKSPACE_SOURCE_DIR", None)
        return subprocess.run(["bash", "scripts/prepare_workspace.sh", *args],
                              cwd=self.studio, env=env, text=True, capture_output=True)

    def test_auto_discovery_and_allowlist(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        ctx = self.studio / "workspace-build-context"
        actual = {str(p.relative_to(ctx)) for p in ctx.rglob("*") if p.is_file()}
        self.assertEqual(actual, set(FILES) | {".dockerignore", ".vulnexia-staged","workspace_ollama.py"})
        self.assertEqual(stat.S_IMODE((ctx / "server.py").stat().st_mode), 0o644)
        self.assertEqual(stat.S_IMODE((ctx / "public").stat().st_mode), 0o755)
        self.assertEqual(stat.S_IMODE(ctx.stat().st_mode), 0o700)
        self.assertIn("VULNEXIA_STUDIO_SELECTOR_DIAGNOSTICS_V1",(ctx/"engine.py").read_text())
        self.assertNotIn("VULNEXIA_STUDIO_SELECTOR_DIAGNOSTICS_V1",(self.source/"engine.py").read_text())
        self.assertEqual(self.invoke().returncode, 0)
        shutil.rmtree(self.source)
        self.assertEqual(self.invoke().returncode, 0)
        self.assertEqual((ctx/"engine.py").read_text().count("# VULNEXIA_STUDIO_SELECTOR_DIAGNOSTICS_V1"),1)
    def test_missing_response_is_recoverable_only_on_expected_page(self):
        import json
        from types import SimpleNamespace
        self.assertEqual(self.invoke().returncode,0)
        ctx=self.studio/"workspace-build-context"
        engine=(ctx/"engine.py").read_text()
        baseline={"code":"selector_missing","status":200,"answer":0,"footer":0,
                  "main":2,"search_results":0,"access":False,"google_search_page":True}
        for changes,expected in [
            ({},"workspace_response_missing"),
            ({"google_search_page":False},"workspace_selector"),
            ({"status":403},"workspace_selector"),
            ({"code":"selector_ambiguous"},"workspace_selector"),
            ({"code":"selector_invalid"},"workspace_selector"),
            ({"footer":1},"workspace_selector"),
            ({"search_results":1},"workspace_selector"),
            ({"code":"access","access":True},"workspace_access"),
            ({"access":True},"workspace_selector"),
            ({"code":"http_error"},"workspace_engine_http"),
        ]:
            with self.subTest(changes=changes):
                data=dict(baseline,**changes)
                ns={"EngineError":RuntimeError,"proc":SimpleNamespace(returncode=1),
                    "answer":"","diagnostic":"GAI_DIAGNOSTIC "+json.dumps(data)}
                from unittest.mock import patch
                exec(engine,ns)
                with patch.dict(os.environ,{"WORKSPACE_ENGINE":"google_ai"}):
                    with self.assertRaisesRegex(RuntimeError,expected): ns["invoke"]("test")

    def test_upgrade_v1_context_is_idempotent(self):
        from scripts.patch_workspace_context import MARK,CLI_PATCH,ENGINE_INSERT,patch_context
        (self.source/"scripts/patch_cli.py").write_text("from pathlib import Path\np=Path('/app/cli/gai.js')\np.write_text('previousMarkdown')\n"+CLI_PATCH)
        (self.source/"engine.py").write_text("def invoke():\n    if True:\n        "+MARK+"\n"+ENGINE_INSERT+"\n")
        patch_context(self.source)
        first=[(self.source/f).read_text() for f in ("scripts/patch_cli.py","engine.py")]
        self.assertIn("google_search_page",first[0])
        self.assertIn("workspace_response_missing",first[1])
        patch_context(self.source)
        self.assertEqual(first,[(self.source/f).read_text() for f in ("scripts/patch_cli.py","engine.py")])

    def test_local_backend_dispatch_and_health_no_google_fallback(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import MagicMock,patch
        self.assertEqual(self.invoke().returncode,0)
        ctx=self.studio/"workspace-build-context"
        engine=(ctx/"engine.py").read_text()
        server=(ctx/"server.py").read_text()
        ns={"EngineError":RuntimeError}
        exec(engine,ns);exec(server,ns)
        adapter=MagicMock()
        adapter.generate_ollama.return_value=("Texte",False)
        with patch.dict(sys.modules,{"workspace_ollama":adapter}),patch.dict(os.environ,{"WORKSPACE_ENGINE":"ollama"}):
            self.assertEqual(ns["health"]()["engine"],"ollama")
            self.assertEqual(ns["invoke"]("test"),("Texte",False))
            adapter.generate_ollama.assert_called_once_with("test",RuntimeError)
            adapter.generate_ollama.side_effect=RuntimeError("local failure")
            with self.assertRaisesRegex(RuntimeError,"local failure"): ns["invoke"]("test")
        with patch.dict(os.environ,{"WORKSPACE_ENGINE":"invalid"}):
            self.assertEqual(ns["health"]()["engine"],"invalid")
            with self.assertRaisesRegex(RuntimeError,"workspace_config"): ns["invoke"]("test")

    def test_incomplete_source_fails_without_modifying_context(self):
        self.assertEqual(self.invoke().returncode, 0)
        (self.source / "server.py").unlink()
        result = self.invoke(str(self.source))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("server.py", result.stderr)
        self.assertTrue((self.studio / "workspace-build-context/server.py").is_file())
    def test_unmanaged_context_is_not_replaced(self):
        ctx = self.studio / "workspace-build-context"
        ctx.mkdir()
        (ctx / "important.txt").write_text("keep")
        self.assertNotEqual(self.invoke().returncode, 0)
        self.assertEqual((ctx / "important.txt").read_text(), "keep")
