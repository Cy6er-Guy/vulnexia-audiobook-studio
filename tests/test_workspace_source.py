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
        for filename in FILES:
            p = self.source / filename
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("test build input")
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
        self.assertEqual(actual, set(FILES) | {".dockerignore", ".vulnexia-staged"})
        self.assertEqual(stat.S_IMODE((ctx / "server.py").stat().st_mode), 0o644)
        self.assertEqual(stat.S_IMODE((ctx / "public").stat().st_mode), 0o755)
        self.assertEqual(stat.S_IMODE(ctx.stat().st_mode), 0o700)
        self.assertEqual(self.invoke().returncode, 0)
        shutil.rmtree(self.source)
        self.assertEqual(self.invoke().returncode, 0)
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
