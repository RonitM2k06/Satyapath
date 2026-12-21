"""Where each evaluation split lives: (labels csv, folder with the files)."""
from __future__ import annotations

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPLITS = {"tune": ("data/labels.csv", "data/synthetic"), "dev": ("data/labels.csv", "data/synthetic"),
          "heldout": ("data/heldout_labels.csv", "data/heldout")}


def load(split: str) -> tuple[list[dict], Path]:
    labels, folder = SPLITS[split]
    rows = [r for r in csv.DictReader(open(ROOT / labels, encoding="utf-8")) if r["split"] == split]
    return rows, ROOT / folder
