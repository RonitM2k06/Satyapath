"""Run the full pipeline (core.pipeline.analyse_file, as it is in the working tree) on one named evaluation set,
one file at a time, in a temporary database and workspace. Saves per-file results and prints the metrics.

Sets (DEV = may be looked at while tuning; TEST = locked until the final evaluation):
  dev_synth        tune + dev of data/labels.csv (synthetic)
  dev_heldout_old  the previous held-out set, data/heldout (now DEV)
  dev_aiforge42    AIForge-Doc sample, seed 42 (25 forged + 25 genuine)
  dev_clones       30 synthetic copy-move clones on AIForge pages (all forged)
  test_synth       new synthetic set, seed 1001, data/test_labels.csv   (LOCKED)
  test_aiforge43   new AIForge sample, seed 43, no file shared with seed 42 (LOCKED)

Usage: .venv\\Scripts\\python.exe scripts\\eval_sets.py --set dev_synth --tag baseline
Writes: data/eval_sets/<set>_<tag>.json
"""
import argparse
import csv
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

cv2.setNumThreads(2)

from core import intake, pipeline  # noqa: E402
from core.config import load_config  # noqa: E402
from db import store  # noqa: E402

THR = load_config()["verdict_thresholds"]["needs_review"]
OUT = ROOT / "data" / "eval_sets"
AIF = ROOT / "data" / "external" / "aiforge"


def labelled_csv(path, folder, splits=None):
    rows = []
    for r in csv.DictReader(open(path, encoding="utf-8")):
        if splits and r["split"] not in splits:
            continue
        rows.append({"name": r["file"], "path": ROOT / folder / r["file"], "y": int(r["is_tampered"]),
                     "type": r["tamper_type"], "split": r["split"]})
    return rows


def aiforge(folder, names_file):
    names = (folder / names_file).read_text(encoding="utf-8").split()
    rows = []
    for n in names:
        rows.append({"name": n, "path": folder / "forged" / n, "y": 1, "type": "aiforge_forged", "split": "aiforge"})
        rows.append({"name": n, "path": folder / "genuine" / n, "y": 0, "type": "aiforge_genuine", "split": "aiforge"})
    return rows


def items(name):
    if name == "dev_synth":
        return labelled_csv(ROOT / "data" / "labels.csv", "data/synthetic", splits={"tune", "dev"})
    if name == "dev_heldout_old":
        return labelled_csv(ROOT / "data" / "heldout_labels.csv", "data/heldout")
    if name == "dev_aiforge42":
        return aiforge(AIF, "sample_names.txt")
    if name == "test_aiforge43":
        return aiforge(AIF.parent / "aiforge43", "sample_names.txt")
    if name == "test_synth":
        return labelled_csv(ROOT / "data" / "test_labels.csv", "data/test_synth")
    if name == "dev_clones":
        rows = []
        for c in json.loads((ROOT / "data" / "external" / "clones" / "manifest.json").read_text(encoding="utf-8")):
            rows.append({"name": c["file"], "path": ROOT / "data" / "external" / "clones" / c["file"], "y": 1,
                         "type": "clone_" + c["type"], "split": "clones"})
        return rows
    raise SystemExit(f"unknown set {name}")


def metrics(recs):
    pos = [r for r in recs if r["y"]]
    neg = [r for r in recs if not r["y"]]
    tp = sum(r["flagged"] for r in pos)
    fp = sum(r["flagged"] for r in neg)
    out = {"positives": len(pos), "negatives": len(neg), "recall": tp / len(pos) if pos else None,
           "precision": tp / (tp + fp) if tp + fp else None,
           "false_alarm_rate": fp / len(neg) if neg else None,
           "seconds_per_file": sum(r["seconds"] for r in recs) / max(1, len(recs))}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", required=True)
    ap.add_argument("--tag", required=True)
    a = ap.parse_args()
    rows = items(a.set)
    mods = pipeline.enabled_modules()
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="satyapath_set_"))
    conn = store.connect(str(tmp / "s.db"))
    cid = store.create_case(conn, a.set, "eval")
    ws = tmp / "ws"
    ws.mkdir()
    recs = []
    try:
        for i, r in enumerate(rows, 1):
            f = intake.ingest(cid, [r["path"]], "eval", conn=conn, workspace=ws)[0]
            t = time.perf_counter()
            res = pipeline.analyse_file(f.file_id, conn, "eval", mods)
            dt = time.perf_counter() - t
            recs.append({"name": r["name"], "split": r["split"], "type": r["type"], "y": r["y"],
                         "score": round(res.score, 2), "verdict": res.verdict, "flagged": res.score >= THR,
                         "module_scores": {k: round(v, 3) for k, v in res.module_scores.items()},
                         "seconds": round(dt, 2)})
            print(f"[{i}/{len(rows)}] {r['name']:28s} y={r['y']} score={res.score:6.2f} {'FLAG' if res.score >= THR else '    '} ({dt:.1f}s)",
                  flush=True)
            store.clear_findings(conn, f.file_id)
    finally:
        conn.close()
        shutil.rmtree(tmp, ignore_errors=True)
    (OUT / f"{a.set}_{a.tag}.json").write_text(json.dumps(recs, indent=1), encoding="utf-8")
    m = metrics(recs)
    print(f"\n=== {a.set} [{a.tag}] modules {mods} threshold {THR} ===")
    print(json.dumps(m, indent=1))
    print(f"torch loaded: {'torch' in sys.modules}")


if __name__ == "__main__":
    main()
