"""Paths, settings and the exclusions list. The desk home is $SQ_DESK_HOME or the current folder."""
import os
import re
from pathlib import Path

import yaml
from dotenv import load_dotenv

SUFFIXES = {"inc", "llc", "ltd", "corp", "corporation", "co", "company", "gmbh", "plc", "limited"}


def home() -> Path:
    root = Path(os.environ.get("SQ_DESK_HOME") or Path.cwd()).resolve()
    load_dotenv(root / ".env")
    for d in ("data", "outbox", "exports"):
        (root / d).mkdir(exist_ok=True)
    return root


def settings(root: Path) -> dict:
    return yaml.safe_load((root / "config" / "settings.yaml").read_text()) or {}


def normalize_company(name: str | None) -> str:
    words = re.sub(r"[^a-z0-9 ]+", " ", (name or "").lower()).split()
    while words and words[-1] in SUFFIXES:
        words.pop()
    return " ".join(words)


def exclusions(root: Path) -> set[str]:
    path = root / "config" / "exclusions.txt"
    if not path.exists():
        return set()
    lines = (line.strip() for line in path.read_text().splitlines())
    return {normalize_company(line) for line in lines if line and not line.startswith("#")} - {""}


def is_excluded(company: str | None, excluded: set[str]) -> bool:
    return bool(company) and normalize_company(company) in excluded
