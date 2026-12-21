"""Fit the fusion logistic regression on the TUNE and DEV splits and write it to config.yaml (`fusion_model`).

Runs the enabled modules on each tune/dev file, one at a time, caching the per-file features in
eval/features_<split>.json (partial results are written every 5 files). Usage:
    python eval/fit_fusion.py [--limit N] [--refit] [--no-write]
"""
from __future__ import annotations

import argparse
import warnings
warnings.filterwarnings("ignore", category=FutureWarning)
import csv
import json
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
cv2.setNumThreads(2)

import numpy as np  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.model_selection import LeaveOneOut, cross_val_predict  # noqa: E402

from core import fusion, intake, pipeline  # noqa: E402
from core.models import Finding  # noqa: E402
import splits  # noqa: E402  (eval/ is on sys.path when run as a script)
from db import store  # noqa: E402

SPLITS = ("tune", "dev")   # fixed on purpose: this script must never see the held-out set


def cache_path(split):
    return ROOT / "eval" / f"features_{split}.json"


def collect(split, limit=None, refit=False) -> list[dict]:
    assert split in SPLITS
    rows, folder = splits.load(split)
    if limit:
        rows = rows[:limit]
    cp = cache_path(split)
    cache = {} if refit or not cp.exists() else {d["file"]: d for d in json.loads(cp.read_text())}
    mods = pipeline.enabled_modules()
    conn = store.connect(":memory:")
    cid = store.create_case(conn, f"fit-{split}", "eval")
    tmp = Path(tempfile.mkdtemp(prefix="satyapath_fit_"))
    print(f"[{split}] free RAM {pipeline.free_ram_mb()} MB; modules {mods}; {len(rows)} files", flush=True)
    out = []
    for i, r in enumerate(rows, 1):
        d = cache.get(r["file"])
        if d is None or set(d["module_scores"]) != set(mods):
            f = intake.ingest(cid, [folder / r["file"]], "eval", conn=conn, workspace=tmp)[0]
            t = time.perf_counter()
            res = pipeline.analyse_file(f.file_id, conn, "eval", mods)
            d = {"file": r["file"], "split": split, "kind": r["kind"], "y": int(r["is_tampered"]), "type": r["tamper_type"],
                 "module_scores": res.module_scores, "max_severity": fusion.max_severity(res.findings),
                 "types": sorted({x.type for x in res.findings if x.score > 0}), "seconds": round(time.perf_counter() - t, 2)}
        out.append(d)
        print(f"[{split} {i}/{len(rows)}] {r['file']:<28} " + " ".join(f"{k}={v:.2f}" for k, v in d["module_scores"].items()), flush=True)
        if i % 5 == 0:
            cp.write_text(json.dumps(out, indent=1))
    cp.write_text(json.dumps(out, indent=1))
    return out


def flags(data, model_or_cfg=None, thr=40.0):
    """(tp, fn, fp, tn) of the files when scored with the model in config (or the given model)."""
    from core.config import load_config
    m = model_or_cfg or load_config()["fusion_model"]
    tp = fn = fp = tn = 0
    for d in data:
        p = 100 * fusion.probability(m, d["module_scores"], [Finding(1, "B", "t", d["max_severity"])]) >= thr
        tp += p and d["y"]; fn += (not p) and d["y"]; fp += p and not d["y"]; tn += (not p) and not d["y"]
    return int(tp), int(fn), int(fp), int(tn)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--refit", action="store_true", help="ignore cached features")
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args()
    data = [d for sp in SPLITS for d in collect(sp, a.limit, a.refit)]
    names = sorted(data[0]["module_scores"]) + ["max_severity"]
    X = np.array([[d["max_severity"] if n == "max_severity" else d["module_scores"][n] for n in names] for d in data])
    y = np.array([d["y"] for d in data])
    if len(set(y)) < 2:
        print("need both classes to fit"); return
    mk = lambda: LogisticRegression(C=1.0, class_weight="balanced", max_iter=1000)
    clf = mk().fit(X, y)
    p_loo = cross_val_predict(mk(), X, y, cv=LeaveOneOut(), method="predict_proba")[:, 1] if len(y) > 3 else clf.predict_proba(X)[:, 1]
    for tag, p in (("fit (resubstitution)", clf.predict_proba(X)[:, 1]), ("leave-one-out", p_loo)):
        pred = p * 100 >= 40
        tp, fp = int((pred & (y == 1)).sum()), int((pred & (y == 0)).sum())
        print(f"{tag}: flagged tampered {tp}/{int((y == 1).sum())}, false alarms {fp}/{int((y == 0).sum())}  (tune+dev, {len(y)} files)")
    model = {"features": names, "coef": [round(float(c), 4) for c in clf.coef_[0]],
             "intercept": round(float(clf.intercept_[0]), 4), "fitted_on": f"tune+dev ({len(y)} files)"}
    print("model:", model)
    if not a.no_write and not a.limit:
        cfg = (ROOT / "config.yaml").read_text(encoding="utf-8")
        cfg = re.sub(r"\n# Fitted fusion model.*?(?=\n\S|\Z)", "", cfg, flags=re.S)
        cfg = cfg.rstrip("\n") + "\n\n# Fitted fusion model (eval/fit_fusion.py, tune+dev splits only). score = 100 * sigmoid(intercept + coef . features)\nfusion_model:\n"
        cfg += f"  features: {json.dumps(model['features'])}\n  coef: {json.dumps(model['coef'])}\n  intercept: {model['intercept']}\n  fitted_on: \"{model['fitted_on']}\"\n"
        (ROOT / "config.yaml").write_text(cfg, encoding="utf-8")
        print("written to config.yaml")


if __name__ == "__main__":
    main()
