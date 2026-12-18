"""Load config.yaml and resolve repo-relative paths."""
from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def load_config(path: str | Path | None = None) -> dict:
    with open(path or ROOT / "config.yaml", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def resolve(p: str | Path) -> Path:
    """Absolute path; relative ones are taken from the repo root."""
    p = Path(p)
    return p if p.is_absolute() else ROOT / p
