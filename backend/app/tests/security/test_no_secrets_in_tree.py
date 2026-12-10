"""Regression guard: no high-confidence credential patterns in any tracked file (the repository will be
public). The full-history scan (git log -p) is in scripts/security_scan.ps1."""

from __future__ import annotations

import re
import shutil
import subprocess  # nosec B404 - runs git with a fixed argument list, no shell

import pytest

from app.core.config import REPO_DIR

# Provider-specific token formats: a match is almost certainly a real credential.
HIGH_CONFIDENCE = {
    "google_api_key": r"AIza[0-9A-Za-z_\-]{35}",
    "private_key_block": r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY",
    "github_token": r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36}\b|github_pat_[A-Za-z0-9_]{60,}",  # nosec B105
    "aws_access_key": r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
    "slack_token": r"\bxox[abprs]-[A-Za-z0-9-]{10,}",  # nosec B105
    "openai_style_key": r"\bsk-(?:proj-)?[A-Za-z0-9_\-]{32,}",
    "anthropic_key": r"\bsk-ant-[A-Za-z0-9_\-]{20,}",
}


def _tracked_files() -> list[str]:
    git = shutil.which("git")
    if git is None:
        pytest.skip("git not available")
    out = subprocess.run([git, "-C", str(REPO_DIR), "ls-files", "-z"], capture_output=True, check=False)  # nosec B603
    if out.returncode != 0:
        pytest.skip("not a git checkout")
    return [p for p in out.stdout.decode("utf-8", "replace").split("\0") if p]


def test_no_credentials_in_tracked_files() -> None:
    patterns = {name: re.compile(rx) for name, rx in HIGH_CONFIDENCE.items()}
    findings: list[str] = []
    for rel in _tracked_files():
        path = REPO_DIR / rel
        if not path.is_file() or path.suffix.lower() in {".png", ".jpg", ".pdf", ".db", ".woff", ".woff2", ".ico"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for name, rx in patterns.items():
            for m in rx.finditer(text):
                findings.append(f"{rel}: {name} ({m.group(0)[:8]}...)")
    assert findings == [], "\n".join(findings)


def test_env_files_are_ignored_and_not_tracked() -> None:
    tracked = _tracked_files()
    assert not [p for p in tracked if p.split("/")[-1] == ".env"]
    ignore = (REPO_DIR / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in ignore
