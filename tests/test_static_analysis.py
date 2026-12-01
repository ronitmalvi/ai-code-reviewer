from app.static_analysis import run_ruff

CODE = """import os
import subprocess

def run(cmd):
    return subprocess.call(cmd, shell=True)

def unused():
    password = "hunter2"
    return eval("1+1")
"""


def test_only_findings_on_added_lines_are_kept():
    # Line 9 has eval() (security rule S307); line 1 has an unused import (F401)
    findings = run_ruff("pkg/util.py", CODE, added_lines={9})
    assert findings, "expected a finding on line 9"
    assert all(f.line == 9 for f in findings)
    assert all(f.path == "pkg/util.py" for f in findings)


def test_non_python_files_are_ignored():
    assert run_ruff("main.go", "package main", {1}) == []
