"""Every relative link in the tracked Markdown docs points at a tracked file or folder.

A link to a moved, renamed or git-ignored file passes on the laptop that has it and breaks for every reader of
the published repository. The change log is excluded (it records history, including paths that no longer
exist); #anchors and external URLs are not checked.
"""

from __future__ import annotations

import re
import shutil
import subprocess  # nosec B404 - runs git with a fixed argument list, no shell
from pathlib import PurePosixPath
from urllib.parse import unquote

import pytest

from app.core.config import REPO_DIR

EXCLUDED = {"docs/CHANGELOG.md"}
LINK = re.compile(r"!?\[(?:[^\[\]]|\[[^\]]*\])*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
CODE_SPAN = re.compile(r"(`+)(?:(?!\1).)+?\1")
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def _tracked_files() -> set[str]:
    git = shutil.which("git")
    if git is None:
        pytest.skip("git not available")
    out = subprocess.run([git, "-C", str(REPO_DIR), "ls-files", "-z"], capture_output=True, check=False)  # nosec B603
    if out.returncode != 0:
        pytest.skip("not a git checkout")
    return {p for p in out.stdout.decode("utf-8", "replace").split("\0") if p}


def _link_targets(text: str) -> list[tuple[int, str]]:
    """(line number, target) of every inline link or image outside fenced code blocks and code spans."""
    found, fence = [], ""
    for no, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip()
        if fence:
            fence = "" if stripped.startswith(fence) else fence
            continue
        if stripped.startswith(("```", "~~~")):
            fence = stripped[:3]
            continue
        found += [(no, m.group(1)) for m in LINK.finditer(CODE_SPAN.sub("", line))]
    return found


def _resolve(doc: str, target: str) -> str | None:
    """Repository-relative path of a link target, or None when it leaves the repository."""
    parts: list[str] = []
    for part in PurePosixPath(PurePosixPath(doc).parent, target).parts:
        if part == "..":
            if not parts:
                return None
            parts.pop()
        elif part != ".":
            parts.append(part)
    return "/".join(parts)


def test_relative_doc_links_point_at_tracked_files() -> None:
    tracked = _tracked_files()
    folders = {str(parent) for p in tracked for parent in PurePosixPath(p).parents if str(parent) != "."}
    docs = sorted(p for p in tracked if p.endswith(".md") and p not in EXCLUDED)
    assert "README.md" in docs
    checked, broken = 0, []
    for doc in docs:
        for no, target in _link_targets((REPO_DIR / doc).read_text(encoding="utf-8")):
            path = unquote(target.split("#", 1)[0].split("?", 1)[0])
            if not path or SCHEME.match(path) or path.startswith("//"):
                continue
            checked += 1
            dest = _resolve("README.md", path.lstrip("/")) if path.startswith("/") else _resolve(doc, path)
            if dest is None or (dest not in tracked and dest not in folders):
                broken.append(f"{doc}:{no}: {target}")
    assert checked >= 10, "the link pattern no longer finds the docs' relative links"
    assert not broken, f"links to files that are not in the repository: {broken}"
