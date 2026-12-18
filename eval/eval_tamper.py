"""Evaluate Module B (ELA + noise) on the TUNE split only.

Prints mean/median score for genuine vs tampered per kind, and how many tampered files have at least one
region overlapping the labelled bbox (IoU > 0.1). Usage: python eval/eval_tamper.py [--split tune]
"""
from __future__ import annotations

import argparse
import csv
import statistics as st
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import intake, tamper  # noqa: E402
from db import store  # noqa: E402

PDF_SCALE = 200 / 72  # labels for PDFs are in points; page images are 200 dpi


def parse_boxes(s: str, is_pdf: bool):
    out = []
    for b in filter(None, s.split("|")):
        x, y, w, h = (float(v) for v in b.split())
        k = PDF_SCALE if is_pdf else 1.0
        out.append((x * k, y * k, w * k, h * k))
    return out


def iou(a, b):
    ax1, ay1, bx1, by1 = a[0] + a[2], a[1] + a[3], b[0] + b[2], b[1] + b[3]
    iw, ih = min(ax1, bx1) - max(a[0], b[0]), min(ay1, by1) - max(a[1], b[1])
    if iw <= 0 or ih <= 0:
        return 0.0
    inter = iw * ih
    return inter / (a[2] * a[3] + b[2] * b[3] - inter)


def run(split: str = "tune", verbose: bool = False):
    rows = [r for r in csv.DictReader(open(ROOT / "data" / "labels.csv", encoding="utf-8")) if r["split"] == split]
    tmp = Path(tempfile.mkdtemp(prefix="satyapath_eval_"))
    conn = store.connect(":memory:")
    cid = store.create_case(conn, f"eval-{split}", "eval")
    res = []
    for r in rows:
        f = intake.ingest(cid, [ROOT / "data" / "synthetic" / r["file"]], "eval", conn=conn, workspace=tmp)[0]
        mr = tamper.analyse(f.file_id, conn=conn, actor="eval")
        by = defaultdict(float)
        for fd in mr.findings:
            by[fd.type] = max(by[fd.type], fd.score)
        boxes = parse_boxes(r["bbox"], r["file"].endswith(".pdf"))
        hit = {t: any(iou(fd.bbox, b) > 0.1 for fd in mr.findings if fd.type == t for b in boxes)
               for t in ("ela_region", "noise_inconsistency")}
        hit["any"] = hit["ela_region"] or hit["noise_inconsistency"]
        res.append(dict(r, score=mr.score, ela=by["ela_region"], noise=by["noise_inconsistency"], hit=hit,
                        nreg=len(mr.findings)))
        if verbose:
            print(f"{r['is_tampered']} {r['tamper_type']:<15} {r['file']:<26} B={mr.score:.2f} ela={by['ela_region']:.2f} "
                  f"noise={by['noise_inconsistency']:.2f} regions={len(mr.findings)} hit={hit['any']}")
    return res


def summarise(res, split):
    def stats(v):
        return f"{st.mean(v):.3f}/{st.median(v):.3f}" if v else "   -   "
    print(f"\n=== Module B on the {split.upper()} split ({len(res)} files): score mean/median ===")
    print(f"{'kind':<8}{'n_gen':>6}{'n_tam':>6}   {'genuine B':>13}{'tampered B':>13}   {'gen ELA':>13}{'tam ELA':>13}   {'gen noise':>13}{'tam noise':>13}")
    for kind in ["upi", "chat", "notice", "cert", "pdf", "ALL"]:
        g = [x for x in res if (kind == "ALL" or x["kind"] == kind) and not int(x["is_tampered"])]
        t = [x for x in res if (kind == "ALL" or x["kind"] == kind) and int(x["is_tampered"])]
        print(f"{kind:<8}{len(g):>6}{len(t):>6}   {stats([x['score'] for x in g]):>13}{stats([x['score'] for x in t]):>13}   "
              f"{stats([x['ela'] for x in g]):>13}{stats([x['ela'] for x in t]):>13}   "
              f"{stats([x['noise'] for x in g]):>13}{stats([x['noise'] for x in t]):>13}")
    print("\nTampered files with >=1 region overlapping the labelled bbox (IoU > 0.1):")
    print(f"{'tamper_type':<17}{'n':>3}{'any':>6}{'ELA':>6}{'noise':>7}")
    for tt in sorted({x["tamper_type"] for x in res if int(x["is_tampered"])}):
        t = [x for x in res if x["tamper_type"] == tt]
        print(f"{tt:<17}{len(t):>3}{sum(x['hit']['any'] for x in t):>6}{sum(x['hit']['ela_region'] for x in t):>6}"
              f"{sum(x['hit']['noise_inconsistency'] for x in t):>7}")
    t = [x for x in res if int(x["is_tampered"])]
    print(f"{'ALL tampered':<17}{len(t):>3}{sum(x['hit']['any'] for x in t):>6}{sum(x['hit']['ela_region'] for x in t):>6}"
          f"{sum(x['hit']['noise_inconsistency'] for x in t):>7}")
    g = [x for x in res if not int(x["is_tampered"])]
    for thr in (0.3, 0.5):
        print(f"genuine files with B score >= {thr}: {sum(x['score'] >= thr for x in g)}/{len(g)}   "
              f"tampered with B score >= {thr}: {sum(x['score'] >= thr for x in t)}/{len(t)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="tune", choices=["tune"], help="only the tune split is allowed while tuning")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    summarise(run(a.split, a.verbose), a.split)
