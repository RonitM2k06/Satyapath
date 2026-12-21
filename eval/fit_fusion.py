"""Fit the fusion logistic regression on the TUNE split only and write it to config.yaml (`fusion_model`).

Runs modules B, C, D (and A if enabled) on each tune file, one at a time, caching the per-file features in
eval/features_tune.json (partial results are written every 5 files). Usage:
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
from db import store  # noqa: E402

CACHE = ROOT / "eval" / "features_tune.json"
SPLIT = "tune"   # fixed on purpose: this script must never see the test split


def collect(limit=None, refit=False) -> list[dict]:
    rows = [r for r in csv.DictReader(open(ROOT / "data" / "labels.csv", encoding="utf-8")) if r["split"] == SPLIT]
    if limit:
        rows = rows[:limit]
    cache = {} if refit or not CACHE.exists() else {d["file"]: d for d in json.loads(CACHE.read_text())}
    mods = pipeline.enabled_modules()
    conn = store.connect(":memory:")
    cid = store.create_case(conn, "fit-tune", "eval")
    tmp = Path(tempfile.mkdtemp(prefix="satyapath_fit_"))
    print(f"free RAM {pipeline.free_ram_mb()} MB; modules {mods}; {len(rows)} tune files", flush=True)
    out = []
    for i, r in enumerate(rows, 1):
        d = cache.get(r["file"])
        if d is None or set(d["module_scores"]) != set(mods):
            f = intake.ingest(cid, [ROOT / "data" / "synthetic" / r["file"]], "eval", conn=conn, workspace=tmp)[0]
            t = time.perf_counter()
            res = pipeline.analyse_file(f.file_id, conn, "eval", mods)
            d = {"file": r["file"], "y": int(r["is_tampered"]), "type": r["tamper_type"], "module_scores": res.module_scores,
                 "max_severity": fusion.max_severity(res.findings), "seconds": round(time.perf_counter() - t, 2)}
        out.append(d)
        print(f"[{i}/{len(rows)}] {r['file']:<28} {d['module_scores']} sev={d['max_severity']:.2f}", flush=True)
        if i % 5 == 0:
            CACHE.write_text(json.dumps(out, indent=1))
    CACHE.write_text(json.dumps(out, indent=1))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--refit", action="store_true", help="ignore cached features")
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args()
    data = collect(a.limit, a.refit)
    names = sorted(data[0]["module_scores"]) + ["max_severity"]
    X = np.array([[d["max_severity"] if n == "max_severity" else d["module_scores"][n] for n in names] for d in data])
    y = np.array([d["y"] for d in data])
    if len(set(y)) < 2:
        print("need both classes to fit"); return
    clf = LogisticRegression(C=1.0, class_weight="balanced", max_iter=1000)
    clf.fit(X, y)
    p_loo = cross_val_predict(LogisticRegression(C=1.0, class_weight="balanced", max_iter=1000), X, y, cv=LeaveOneOut(),
                              method="predict_proba")[:, 1] if len(y) > 3 else clf.predict_proba(X)[:, 1]
    for tag, p in (("fit (resubstitution)", clf.predict_proba(X)[:, 1]), ("leave-one-out", p_loo)):
        pred = p * 100 >= 40
        tp, fp = int((pred & (y == 1)).sum()), int((pred & (y == 0)).sum())
        print(f"{tag}: flagged tampered {tp}/{int((y == 1).sum())}, false alarms {fp}/{int((y == 0).sum())}")
    model = {"features": names, "coef": [round(float(c), 4) for c in clf.coef_[0]],
             "intercept": round(float(clf.intercept_[0]), 4), "fitted_on": f"{SPLIT} ({len(y)} files)"}
    print("model:", model)
    if not a.no_write and not a.limit:
        cfg = (ROOT / "config.yaml").read_text(encoding="utf-8")
        cfg = re.sub(r"\n# Fitted fusion model.*?(?=\n\S|\Z)", "", cfg, flags=re.S)
        cfg = cfg.rstrip("\n") + "\n\n# Fitted fusion model (eval/fit_fusion.py, TUNE split only). score = 100 * sigmoid(intercept + coef . features)\nfusion_model:\n"
        cfg += f"  features: {json.dumps(model['features'])}\n  coef: {json.dumps(model['coef'])}\n  intercept: {model['intercept']}\n  fitted_on: \"{model['fitted_on']}\"\n"
        (ROOT / "config.yaml").write_text(cfg, encoding="utf-8")
        print("written to config.yaml")


if __name__ == "__main__":
    main()
