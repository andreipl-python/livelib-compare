"""Secret scan рабочего дерева (LLC-061).

Regression guard: репозиторий и активный код не содержат hardcoded secrets.
Сканируются production файлы; test fixtures с очевидно fake значениями
не входят в scope.
"""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]

# Telegram bot token: digits:base64-like payload
TELEGRAM_TOKEN_RE = re.compile(r"\b\d{8,12}:[A-Za-z0-9_-]{30,}\b")

# типовые секретные присваивания с длинными значениями
SECRET_ASSIGN_RE = re.compile(
    r"(?i)(?:api[_-]?key|secret|token|password|passwd)\s*=\s*[\"']([^\"']{16,})[\"']"
)

SCANNED_DIRS = ["Base", "scripts", "docs", "tests"]
EXCLUDED_DIRS = {"__pycache__", "node_modules"}
SCANNED_SUFFIXES = {".py", ".html", ".js", ".json", ".md", ".env", ".txt", ".spec"}


def _iter_files():
    for base in SCANNED_DIRS:
        root = ROOT / base
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in SCANNED_SUFFIXES:
                continue
            if any(part in EXCLUDED_DIRS for part in path.parts):
                continue
            yield path


def test_no_telegram_bot_tokens_in_tree():
    offenders = []
    for path in _iter_files():
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in TELEGRAM_TOKEN_RE.finditer(text):
            offenders.append(f"{path.relative_to(ROOT)}: {match.group(0)[:12]}...")
    assert not offenders, "hardcoded telegram tokens: " + repr(offenders)


def test_no_secret_assignments_in_production_code():
    """Нет длинных hardcoded значений в secret-like присваиваниях."""
    offenders = []
    for base in ("Base", "scripts"):
        root = ROOT / base
        if not root.exists():
            continue
        for path in root.rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for match in SECRET_ASSIGN_RE.finditer(text):
                value = match.group(1)
                # очевидно fake/test placeholders допустимы
                if value.lower() in {"fake", "test", "secret", "password", "token"}:
                    continue
                if set(value) == {"*"}:
                    continue
                offenders.append(f"{path.relative_to(ROOT)}: {match.group(0)[:40]}")
    assert not offenders, "hardcoded secrets: " + repr(offenders)


def test_env_files_not_committed():
    """env files с credentials не должны присутствовать в дереве."""
    env_files = [
        p
        for p in ROOT.glob("**/*.env")
        if "venv312" not in p.parts and ".git" not in p.parts and "__pycache__" not in p.parts
    ]
    assert not env_files, [str(p) for p in env_files]


def test_gitignore_covers_secrets():
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "*.env" in gitignore or ".env" in gitignore
