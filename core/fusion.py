"""Fusion of module scores into one 0-100 score, verdict and confidence.

Phase 1 fallback: weighted mean of the available modules with the fixed weights in config.yaml.
(Phase 2 replaces this with a logistic regression fitted on the TUNE split.)
"""
from __future__ import annotations

from core.config import load_config
from core.models import FileResult, Finding


def verdict_for(score: float, cfg: dict | None = None) -> str:
    th = (cfg or load_config())["verdict_thresholds"]
    if score > th["strong_tampering"]:
        return "Strong signs of tampering"
    if score >= th["needs_review"]:
        return "Needs review"
    return "Consistent"


def fuse(file_id: int, module_scores: dict[str, float], findings: list[Finding]) -> FileResult:
    cfg = load_config()
    w = {m: v for m, v in cfg["fusion_weights"].items() if m in module_scores}
    tot = sum(w.values()) or 1.0
    score = 100.0 * sum(w[m] * module_scores[m] for m in w) / tot
    return FileResult(file_id, round(score, 2), verdict_for(score, cfg), "low", dict(module_scores), findings)
