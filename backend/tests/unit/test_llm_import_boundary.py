"""Prove the exact Groq module is the only agent allowed to import httpx."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

BACKEND_ROOT = Path(__file__).resolve().parents[2]
AGENTS_ROOT = BACKEND_ROOT / "app" / "agents"


def test_other_agent_module_importing_httpx_breaks_the_linter_contract() -> None:
    """A temporary non-LLM agent import must fail the exact-module exception."""
    probe = AGENTS_ROOT / f"_httpx_contract_probe_{uuid4().hex}.py"
    linter_name = "lint-imports.exe" if os.name == "nt" else "lint-imports"
    linter = Path(sys.executable).with_name(linter_name)
    try:
        probe.write_text("import httpx\n", encoding="utf-8")
        result = subprocess.run(
            [str(linter)],
            cwd=BACKEND_ROOT,
            capture_output=True,
            check=False,
            text=True,
            timeout=30,
        )
        output = result.stdout + result.stderr
        assert result.returncode != 0
        assert "external HTTP is contained in clients" in output
        assert probe.stem in output
    finally:
        probe.unlink(missing_ok=True)
