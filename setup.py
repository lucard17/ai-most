"""Build hook: the wheel carries the hook entry and the bridge's skills inside the package tree.

A checkout runs them from the repository root (``<root>/bin/aimost-hook``, ``<root>/mcode-skills/...``,
``<root>/skills/...``); an installed package keeps the same relative paths under ``aimost``, so
``codex_setup.code_root()`` finds the hook entry and ``mcode_setup`` its shipped skills without relying on the source
checkout."""

from __future__ import annotations

from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py

ROOT = Path(__file__).resolve().parent
ASSETS = ("bin/aimost-hook", "mcode-skills", "opencode-skills", "opencode-plugin", "skills")


class BuildPy(build_py):
    def run(self):
        super().run()
        for rel in ASSETS:
            src = ROOT / rel
            if not src.exists():
                raise RuntimeError(f"build asset {rel!r} is missing from {ROOT} (check MANIFEST.in and the sdist)")
            files = [src] if src.is_file() else [p for p in src.rglob("*") if p.is_file()]
            if not files:
                raise RuntimeError(f"build asset {rel!r} has no files in {ROOT}")
            for p in files:
                dst = Path(self.build_lib) / "aimost" / p.relative_to(ROOT)
                dst.parent.mkdir(parents=True, exist_ok=True)
                self.copy_file(str(p), str(dst))


setup(cmdclass={"build_py": BuildPy})
