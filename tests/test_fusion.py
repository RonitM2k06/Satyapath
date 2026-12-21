import pytest

from core import fusion
from core.config import load_config
from core.models import Finding

CFG = {"verdict_thresholds": {"needs_review": 40, "strong_tampering": 70},
       "fusion_weights": {"B": 0.5, "C": 0.5},
       "fusion_model": {"features": ["B", "C", "max_severity"], "coef": [2.0, 2.0, 2.0], "intercept": -3.0}}


def f(score, module="B", typ="x"):
    return Finding(1, module, typ, score)


@pytest.mark.parametrize("score,v", [(0, "Consistent"), (39.9, "Consistent"), (40, "Needs review"), (70, "Needs review"),
                                      (70.1, "Strong signs of tampering")])
def test_verdict_thresholds(score, v):
    assert fusion.verdict_for(score, CFG) == v


def test_logistic_model_score_is_probability_times_100():
    r = fusion.fuse(1, {"B": 0.0, "C": 0.0}, [], CFG)
    assert r.score == pytest.approx(100 / (1 + 2.718281828 ** 3), abs=0.1)
    hi = fusion.fuse(1, {"B": 0.9, "C": 0.9}, [f(0.9), f(0.9, "C")], CFG)
    assert hi.score > 70 and hi.verdict == "Strong signs of tampering" and hi.confidence == "high"


def test_confidence_reflects_module_agreement():
    one = fusion.fuse(1, {"B": 0.95, "C": 0.0}, [f(0.95)], CFG)
    two = fusion.fuse(1, {"B": 0.95, "C": 0.9}, [f(0.95), f(0.9, "C")], CFG)
    assert one.confidence != "high" or two.confidence == "high"
    assert two.confidence == "high"


def test_module_error_lowers_confidence():
    a = fusion.fuse(1, {"B": 0.9, "C": 0.9}, [f(0.9), f(0.9, "C")], CFG)
    b = fusion.fuse(1, {"B": 0.9, "C": 0.9}, [f(0.9), f(0.9, "C"), f(0.0, "D", "module_error")], CFG)
    order = ["low", "medium", "high"]
    assert order.index(b.confidence) < order.index(a.confidence)


def test_fallback_weights_without_model():
    cfg = {k: v for k, v in CFG.items() if k != "fusion_model"}
    assert fusion.fuse(1, {"B": 1.0, "C": 1.0}, [], cfg).score == 100.0


def test_repo_config_has_fitted_model_for_known_modules():
    m = load_config()["fusion_model"]
    assert len(m["coef"]) == len(m["features"]) and m["features"][-1] == "max_severity"
