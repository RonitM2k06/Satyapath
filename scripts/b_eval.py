"""Run Module B (core.tamper.analyse, as it is in the working tree) on tune + dev and on the genuine
AIForge pages, in a temporary database and workspace, and save every B finding to JSON.

Usage: .venv\\Scripts\\python.exe scripts\\b_eval.py --tag baseline [--limit N]
Writes: data/external/b_eval/<tag>.json and prints a summary.

Metrics (module level, score = Module B score):
  tampered recall   tampered tune/dev files with B score >= 0.40 / all tampered tune/dev files
  copy-move caught  copy_move tune/dev files with a copy_move finding (score > 0) overlapping the labelled box
  genuine flagged   genuine tune/dev files and genuine AIForge pages with B score >= 0.40
Nothing in core/ is changed by this script.
"""
import argparse
import csv
import json
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

cv2.setNumThreads(2)

from core import intake, tamper  # noqa: E402
from db import store  # noqa: E402

THR = 0.40
OUT_DIR = ROOT / "data" / "external" / "b_eval"


def rows():
    """(name, split, label, is_tampered, tamper_type, bbox, path) for tune + dev, then the genuine AIForge pages."""
    out = []
    for r in csv.DictReader(open(ROOT / "data" / "labels.csv", encoding="utf-8")):
        if r["split"] not in ("tune", "dev"):
            continue
        nums = [int(v) for v in re.findall(r"\d+", r["bbox"])]
        bb = nums[:4] if len(nums) >= 4 else None
        out.append({"name": r["file"], "split": r["split"], "tampered": r["is_tampered"] == "1",
                    "tamper_type": r["tamper_type"], "bbox": bb, "path": str(ROOT / "data" / "synthetic" / r["file"])})
    for p in sorted((ROOT / "data" / "external" / "aiforge" / "genuine").glob("*.png")):
        out.append({"name": p.name, "split": "aiforge_genuine", "tampered": False, "tamper_type": "none",
                    "bbox": None, "path": str(p)})
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    items = rows()
    if a.limit:
        items = items[: a.limit]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="satyapath_beval_"))
    conn = store.connect(str(tmp / "b.db"))
    cid = store.create_case(conn, "b-eval", "diag")
    workspace = tmp / "workspace"
    workspace.mkdir()
    results = []
    t_all = time.perf_counter()
    try:
        for i, it in enumerate(items, 1):
            t = time.perf_counter()
            f = intake.ingest(cid, [Path(it["path"])], "diag", conn=conn, workspace=workspace)[0]
            res = tamper.analyse(f.file_id, conn=conn, actor="diag", save_heatmaps=False)
            fnds = store.list_findings(conn, f.file_id, "B")
            results.append({**{k: v for k, v in it.items() if k != "path"}, "score": round(res.score, 4),
                            "seconds": round(time.perf_counter() - t, 2),
                            "findings": [{"id": x.finding_id, "type": x.type, "score": round(x.score, 4),
                                          "bbox": list(x.bbox) if x.bbox else None, "reason": x.reason[:220]}
                                         for x in fnds]})
            print(f"[{i}/{len(items)}] {it['split']:15s} {it['name']:32s} B={res.score:.3f} "
                  f"findings={len(fnds)} ({results[-1]['seconds']}s)", flush=True)
            store.clear_findings(conn, f.file_id)
    finally:
        conn.close()
        shutil.rmtree(tmp, ignore_errors=True)
    (OUT_DIR / f"{a.tag}.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    summarise(results, a.tag, time.perf_counter() - t_all)


def overlaps(a, b) -> bool:
    if not a or not b:
        return False
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return max(ax, bx) < min(ax + aw, bx + bw) and max(ay, by) < min(ay + ah, by + bh)


def summarise(results, tag, total_s):
    tr = [r for r in results if r["tampered"]]
    tr_hit = [r for r in tr if r["score"] >= THR]
    cm = [r for r in tr if r["tamper_type"] == "copy_move"]
    # Either box of a pair can be the one that lands on the labelled clone (pairs are stored in canonical order).
    cm_caught = [r for r in cm if any(f["type"] in ("copy_move", "copy_move_source") and f["score"] > 0
                                      and overlaps(f["bbox"], r["bbox"]) for f in r["findings"])]
    gen_dev = [r for r in results if not r["tampered"] and r["split"] in ("tune", "dev")]
    gen_aif = [r for r in results if r["split"] == "aiforge_genuine"]
    fa_dev = [r for r in gen_dev if r["score"] >= THR]
    fa_aif = [r for r in gen_aif if r["score"] >= THR]
    print(f"\n=== {tag}: {len(results)} files, {total_s:.0f}s total ===")
    print(f"tampered recall (tune+dev, B>=0.40): {len(tr_hit)}/{len(tr)}")
    print(f"copy_move forgeries caught (overlap with labelled box): {len(cm_caught)}/{len(cm)}")
    for r in cm:
        types = sorted({f['type'] for f in r['findings'] if f['score'] > 0})
        print(f"   {r['split']} {r['name']}: B={r['score']:.3f} types={types}")
    print(f"genuine tune+dev flagged (B>=0.40): {len(fa_dev)}/{len(gen_dev)}")
    print(f"genuine AIForge flagged (B>=0.40): {len(fa_aif)}/{len(gen_aif)}")
    from collections import Counter
    c = Counter(f["type"] for r in gen_aif for f in r["findings"] if f["score"] > 0)
    print(f"AIForge genuine findings with score>0, by type (files-counted below): {dict(c)}")
    fc = Counter()
    for r in gen_aif:
        for t in {f["type"] for f in r["findings"] if f["score"] > 0}:
            fc[t] += 1
    print(f"AIForge genuine files firing, by type: {dict(fc)}")


if __name__ == "__main__":
    main()
