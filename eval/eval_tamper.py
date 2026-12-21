"""Evaluate Module B (ELA + noise + JPEG grid) on the TUNE split only.

Prints mean/median score for genuine vs tampered per kind, and how many tampered files have at least one
region overlapping the labelled bbox (IoU > 0.1). Usage: python eval/eval_tamper.py [--split tune]
"""
from __future__ import annotations

import argparse
import csv
import re
import statistics as st
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import intake, tamper  # noqa: E402
import splits  # noqa: E402  (eval/ is on sys.path when run as a script)
from db import store  # noqa: E402

TYPES = ("ela_region", "noise_inconsistency", "jpeg_grid", "copy_move")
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
    rows, folder = splits.load(split)
    tmp = Path(tempfile.mkdtemp(prefix="satyapath_eval_"))
    conn = store.connect(":memory:")
    cid = store.create_case(conn, f"eval-{split}", "eval")
    res = []
    for r in rows:
        f = intake.ingest(cid, [folder / r["file"]], "eval", conn=conn, workspace=tmp)[0]
        mr = tamper.analyse(f.file_id, conn=conn, actor="eval")
        by = defaultdict(float)
        for fd in mr.findings:
            by[fd.type] = max(by[fd.type], fd.score)
        boxes = parse_boxes(r["bbox"], r["file"].endswith(".pdf"))
        hit = {t: any(iou(fd.bbox, b) > 0.1 for fd in mr.findings if fd.type == t for b in boxes) for t in TYPES}
        # copy-move: source vs copy cannot be told apart from matching alone, so either linked box may hit the
        # labelled destination; cm_target counts hits by the box the detector called the target.
        hit["copy_move"] = any(iou(fd.bbox, b) > 0.1 for fd in mr.findings if fd.type in ("copy_move", "copy_move_source") for b in boxes)
        hit["cm_target"] = any(iou(fd.bbox, b) > 0.1 for fd in mr.findings if fd.type == "copy_move" for b in boxes)
        hit["any"] = any(hit[t] for t in TYPES)
        m = re.search(r"forge=(nosave-aligned8|nosave-offset-grid|resample|resave)", r["notes"])
        forge = m.group(1) if m else ("subtle" if r["tamper_type"] == "subtle" else r["tamper_type"] if r["tamper_type"] == "pdf_incremental" else "")
        res.append(dict(r, score=mr.score, ela=by["ela_region"], noise=by["noise_inconsistency"], grid=by["jpeg_grid"], cm=by["copy_move"], hit=hit,
                        nreg=len(mr.findings), forge=forge))
        if verbose:
            print(f"{r['is_tampered']} {r['tamper_type']:<15} {r['file']:<26} B={mr.score:.2f} ela={by['ela_region']:.2f} "
                  f"noise={by['noise_inconsistency']:.2f} grid={by['jpeg_grid']:.2f} cm={by['copy_move']:.2f} regions={len(mr.findings)} hit={hit['any']}")
    return res


def summarise(res, split):
    def stats(v):
        return f"{st.mean(v):.2f}/{st.median(v):.2f}" if v else "  -  "
    print(f"\n=== Module B on the {split.upper()} split ({len(res)} files): score mean/median ===")
    print(f"{'kind':<7}{'gen':>4}{'tam':>4} | {'B gen':>10}{'B tam':>10} | {'ELA gen':>10}{'ELA tam':>10} | {'noise gen':>10}{'noise tam':>10} | {'grid gen':>10}{'grid tam':>10} | {'cm gen':>10}{'cm tam':>10}")
    for kind in ["upi", "chat", "notice", "cert", "pdf", "ALL"]:
        g = [x for x in res if (kind == "ALL" or x["kind"] == kind) and not int(x["is_tampered"])]
        t = [x for x in res if (kind == "ALL" or x["kind"] == kind) and int(x["is_tampered"])]
        row = [stats([x[k] for x in g]) for k in ("score",)] + [stats([x[k] for x in t]) for k in ("score",)]
        for k in ("ela", "noise", "grid", "cm"):
            row += [stats([x[k] for x in g]), stats([x[k] for x in t])]
        print(f"{kind:<7}{len(g):>4}{len(t):>4} | {row[0]:>10}{row[1]:>10} | {row[2]:>10}{row[3]:>10} | {row[4]:>10}{row[5]:>10} | {row[6]:>10}{row[7]:>10} | {row[8]:>10}{row[9]:>10}")

    def overlap_table(title, keyfn, keys):
        print(f"\n{title} (tampered files with >=1 region overlapping the labelled bbox, IoU > 0.1):")
        print(f"{'':<20}{'n':>3}{'any':>5}{'ELA':>5}{'noise':>6}{'grid':>5}{'cm':>4}")
        for k in keys:
            t = [x for x in res if int(x["is_tampered"]) and keyfn(x) == k]
            if t:
                print(f"{k:<20}{len(t):>3}{sum(x['hit']['any'] for x in t):>5}{sum(x['hit']['ela_region'] for x in t):>5}"
                      f"{sum(x['hit']['noise_inconsistency'] for x in t):>6}{sum(x['hit']['jpeg_grid'] for x in t):>5}{sum(x['hit']['copy_move'] for x in t):>4}")
    tam = [x for x in res if int(x["is_tampered"])]
    overlap_table("By tamper type", lambda x: x["tamper_type"], sorted({x["tamper_type"] for x in tam}))
    overlap_table("By forgery method", lambda x: x["forge"], ["nosave-aligned8", "nosave-offset-grid", "resample", "resave", "subtle", "pdf_incremental"])
    print(f"{'ALL tampered':<20}{len(tam):>3}{sum(x['hit']['any'] for x in tam):>5}{sum(x['hit']['ela_region'] for x in tam):>5}"
          f"{sum(x['hit']['noise_inconsistency'] for x in tam):>6}{sum(x['hit']['jpeg_grid'] for x in tam):>5}{sum(x['hit']['copy_move'] for x in tam):>4}")
    g = [x for x in res if not int(x["is_tampered"])]
    print("\nFalse alarms on genuine files (any region of that detector) / files with B score >= 0.3, >= 0.5:")
    print(f"  ELA {sum(x['ela'] > 0 for x in g)}/{len(g)}  noise {sum(x['noise'] > 0 for x in g)}/{len(g)}  grid {sum(x['grid'] > 0 for x in g)}/{len(g)}  copy_move {sum(x['cm'] > 0 for x in g)}/{len(g)}"
          f"   | B>=0.3: genuine {sum(x['score'] >= .3 for x in g)}/{len(g)} vs tampered {sum(x['score'] >= .3 for x in tam)}/{len(tam)}"
          f"   | B>=0.5: genuine {sum(x['score'] >= .5 for x in g)}/{len(g)} vs tampered {sum(x['score'] >= .5 for x in tam)}/{len(tam)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="tune", choices=["tune", "dev"], help="tuning splits only; the held-out set is evaluated by evaluate.py")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    summarise(run(a.split, a.verbose), a.split)
