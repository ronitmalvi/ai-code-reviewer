"""Runs a real linter before asking the LLM anything.

Linters are cheap, fast and never hallucinate. We run Ruff (which includes the
Bandit security rules under the "S" prefix) on each changed Python file and keep
only findings on lines this PR added. The findings are handed to the LLM as hard
facts, which makes its review more accurate.

To add another language later, write a run_<tool>() function with the same
return type and call it from reviewer.py.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

# E/F = errors & pyflakes, B = bugbear (likely bugs), S = bandit (security)
RUFF_RULES = "E9,F,B,S"


@dataclass
class Finding:
    path: str
    line: int
    code: str
    message: str

    def as_text(self) -> str:
        return f"{self.path}:{self.line} [{self.code}] {self.message}"


def _ruff_command() -> list[str]:
    exe = shutil.which("ruff")
    return [exe] if exe else [sys.executable, "-m", "ruff"]


def run_ruff(path: str, content: str, added_lines: set[int]) -> list[Finding]:
    if not path.endswith(".py"):
        return []
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / Path(path).name
        file.write_text(content)
        proc = subprocess.run(
            [*_ruff_command(), "check", "--isolated", "--select", RUFF_RULES,
             "--output-format", "json", "--exit-zero", str(file)],
            capture_output=True,
            text=True,
            timeout=60,
        )
    try:
        raw = json.loads(proc.stdout or "[]")
    except json.JSONDecodeError:
        return []

    findings = []
    for item in raw:
        line = item.get("location", {}).get("row")
        if line in added_lines:
            findings.append(Finding(path, line, item.get("code") or "?", item.get("message", "")))
    return findings
