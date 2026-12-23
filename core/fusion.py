"""Fusion of module scores into one 0-100 score, a verdict and a confidence.

Model: logistic regression over [module scores..., max finding severity], fitted on the TUNE split only
(eval/fit_fusion.py) and stored in config.yaml under `fusion_model`. score = probability * 100.
Without a fitted model, falls back to a weighted mean with the fixed `fusion_weights`.

Verdict: score < 40 "Consistent", 40-70 "Needs review", > 70 "Strong signs of tampering".
Confidence is about agreement between modules, not about the score: a module "flags" when its score >= FLAG.
"AI-assisted - the officer decides": the verdict is a triage hint, never a ruling.
"""
from __future__ import annotations

import math
from typing import Optional

from core.config import load_config
from core.models import FileResult, Finding

LONE_WEAK = 0.5   # a pixel check alone, with every finding weaker than this, is not enough to ask for a review: see fuse()
FLAG = 0.3   # a module score at or above this counts as that module "flagging" the file


def verdict_for(score: float, cfg: Optional[dict] = None) -> str:
    th = (cfg or load_config())["verdict_thresholds"]
    if score > th["strong_tampering"]:
        return "Strong signs of tampering"
    if score >= th["needs_review"]:
        return "Needs review"
    return "Consistent"


def max_severity(findings: list[Finding]) -> float:
    return max((f.score for f in findings), default=0.0)


def feature_vector(names: list[str], module_scores: dict[str, float], findings: list[Finding]) -> list[float]:
    return [max_severity(findings) if n == "max_severity" else float(module_scores.get(n, 0.0)) for n in names]


def probability(model: dict, module_scores: dict[str, float], findings: list[Finding]) -> float:
    x = feature_vector(model["features"], module_scores, findings)
    z = model["intercept"] + sum(c * v for c, v in zip(model["coef"], x))
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))


def confidence_for(score: float, module_scores: dict[str, float], findings: list[Finding], cfg: dict) -> str:
    """high / medium / low from how well the modules agree with the verdict."""
    n_flag = sum(1 for m, s in module_scores.items() if s >= FLAG)
    verdict = verdict_for(score, cfg)
    if verdict == "Strong signs of tampering":
        level = 2 if n_flag >= 2 else 1
    elif verdict == "Needs review":
        level = 1 if n_flag >= 2 else 0
    else:  # Consistent: confident only when no module objects and the score is clearly low
        level = (2 if score < cfg["verdict_thresholds"]["needs_review"] * 0.6 else 1) if n_flag == 0 else 0
    if any(f.type == "module_error" for f in findings):   # a module did not run: less to agree on
        level = max(0, level - 1)
    return ("low", "medium", "high")[level]


def fuse(file_id: int, module_scores: dict[str, float], findings: list[Finding],
         cfg: Optional[dict] = None) -> FileResult:
    cfg = cfg or load_config()
    model = cfg.get("fusion_model")
    if model:
        score = 100.0 * probability(model, module_scores, findings)
    else:
        w = {m: v for m, v in cfg["fusion_weights"].items() if m in module_scores}
        score = 100.0 * sum(w[m] * module_scores[m] for m in w) / (sum(w.values()) or 1.0)
    # Emblems and stamps on genuine scans often give one weak texture finding. Alone it is shown to the officer but does not raise the
    # verdict. A copied area is different: its pixels were compared, so it always counts.
    if (max((v for m, v in module_scores.items() if m != "B"), default=0.0) < FLAG and max_severity(findings) < LONE_WEAK
            and not any(f.type.startswith("copy_move") and f.score > 0 for f in findings)):
        score = min(score, cfg["verdict_thresholds"]["needs_review"] - 1.0)
    score = round(score, 2)
    return FileResult(file_id, score, verdict_for(score, cfg), confidence_for(score, module_scores, findings, cfg),
                      dict(module_scores), findings)
