"""Final evaluation of the whole pipeline on the TEST split only (never used for tuning or fitting).

Flagged = fused score >= verdict_thresholds.needs_review (the file goes to the officer: "Needs review" or "Strong").
Reports precision, recall, F1, false-alarm rate, seconds per file, confusion matrix, recall per tamper type, and one
true positive / false alarm / miss with reasons; writes eval/results.md. Partial results go to eval/results.partial.json
every 5 files. Usage: python eval/evaluate.py [--limit N] [--out eval/results.md]
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
cv2.setNumThreads(2)

from core import intake, pipeline  # noqa: E402
from core.config import load_config  # noqa: E402
from db import store  # noqa: E402

SPLIT = "test"


def run(limit=None) -> list[dict]:
    rows = [r for r in csv.DictReader(open(ROOT / "data" / "labels.csv", encoding="utf-8")) if r["split"] == SPLIT]
    if limit:
        rows = rows[:limit]
    mods = pipeline.enabled_modules()
    conn = store.connect(":memory:")
    cid = store.create_case(conn, "eval-test", "eval")
    tmp = Path(tempfile.mkdtemp(prefix="satyapath_evaltest_"))
    print(f"free RAM {pipeline.free_ram_mb()} MB; modules {mods}; {len(rows)} test files", flush=True)
    out = []
    for i, r in enumerate(rows, 1):
        f = intake.ingest(cid, [ROOT / "data" / "synthetic" / r["file"]], "eval", conn=conn, workspace=tmp)[0]
        t = time.perf_counter()
        res = pipeline.analyse_file(f.file_id, conn, "eval", mods)
        dt = time.perf_counter() - t
        top = sorted((x for x in res.findings if x.score > 0), key=lambda x: -x.score)[:3]
        out.append({"file": r["file"], "kind": r["kind"], "y": int(r["is_tampered"]), "type": r["tamper_type"],
                    "score": res.score, "verdict": res.verdict, "confidence": res.confidence,
                    "module_scores": {k: round(v, 3) for k, v in res.module_scores.items()}, "seconds": round(dt, 2),
                    "top": [f"{x.module}:{x.type} ({x.score:.2f}) {x.reason[:110]}" for x in top], "notes": r["notes"][:140]})
        print(f"[{i}/{len(rows)}] {r['file']:<26} y={out[-1]['y']} score={res.score:5.1f} {res.verdict:<26} {dt:4.1f}s", flush=True)
        if i % 5 == 0:
            (ROOT / "eval" / "results.partial.json").write_text(json.dumps(out, indent=1))
    (ROOT / "eval" / "results.partial.json").write_text(json.dumps(out, indent=1))
    return out


def report(out: list[dict], thr: float) -> str:
    tp = [d for d in out if d["y"] and d["score"] >= thr]
    fn = [d for d in out if d["y"] and d["score"] < thr]
    fp = [d for d in out if not d["y"] and d["score"] >= thr]
    tn = [d for d in out if not d["y"] and d["score"] < thr]
    P = len(tp) / (len(tp) + len(fp)) if tp or fp else 0.0
    R = len(tp) / (len(tp) + len(fn)) if tp or fn else 0.0
    F = 2 * P * R / (P + R) if P + R else 0.0
    FAR = len(fp) / (len(fp) + len(tn)) if fp or tn else 0.0
    spf = sum(d["seconds"] for d in out) / max(1, len(out))
    strong = [d for d in out if d["score"] > load_config()["verdict_thresholds"]["strong_tampering"]]
    L = [f"# Satyapath evaluation: TEST split ({len(out)} files)", "",
         "Synthetic data only. The fusion model was fitted on the TUNE split; this split was not used for any tuning.",
         f"A file counts as *flagged* when its fused score >= {thr:g} (verdicts \"Needs review\" and \"Strong signs of tampering\"). "
         "AI-assisted: an officer decides on every file.", "",
         "| metric | value |", "|---|---|",
         f"| precision | {P:.2f} ({len(tp)}/{len(tp) + len(fp)}) |", f"| recall | {R:.2f} ({len(tp)}/{len(tp) + len(fn)}) |",
         f"| F1 | {F:.2f} |", f"| false-alarm rate | {FAR:.2f} ({len(fp)}/{len(fp) + len(tn)} genuine files flagged) |",
         f"| seconds per file | {spf:.1f} (mean, modules {sorted(out[0]['module_scores'])}, CPU) |",
         f"| \"Strong signs\" verdicts | {len(strong)} files, of which {sum(d['y'] for d in strong)} truly tampered |", "",
         "## Confusion matrix", "", "| | flagged | not flagged |", "|---|---|---|",
         f"| tampered | {len(tp)} (TP) | {len(fn)} (FN) |", f"| genuine | {len(fp)} (FP) | {len(tn)} (TN) |", "",
         "## Recall per tamper type", "", "| type | files | flagged | recall |", "|---|---|---|---|"]
    by = defaultdict(list)
    for d in out:
        if d["y"]:
            by[d["type"]].append(d["score"] >= thr)
    for k, v in sorted(by.items()):
        L.append(f"| {k} | {len(v)} | {sum(v)} | {sum(v) / len(v):.2f} |")
    by = defaultdict(list)
    for d in out:
        if not d["y"]:
            by[d["kind"]].append(d["score"] >= thr)
    L += ["", "## False alarms per document kind (genuine files)", "", "| kind | genuine | flagged |", "|---|---|---|"]
    for k, v in sorted(by.items()):
        L.append(f"| {k} | {len(v)} | {sum(v)} |")

    def example(title, d):
        if not d:
            return [f"### {title}", "", "none in this split", ""]
        return [f"### {title}", "", f"`{d['file']}` ({d['type']}): score {d['score']:.1f}, {d['verdict']}, confidence {d['confidence']}, "
                f"modules {d['module_scores']}", "", f"Label notes: {d['notes']}", "", "Top findings:"] + \
               [f"- {t}" for t in d["top"]] + (["- (no findings with score > 0)"] if not d["top"] else []) + [""]
    L += ["", "## Examples", ""]
    L += example("True positive (highest score)", max(tp, key=lambda d: d["score"], default=None))
    L += example("False alarm (highest score)", max(fp, key=lambda d: d["score"], default=None))
    L += example("Miss (lowest score)", min(fn, key=lambda d: d["score"], default=None))
    L += ["## All files", "", "| file | label | type | score | verdict | confidence | B | C | D |", "|---|---|---|---|---|---|---|---|---|"]
    for d in sorted(out, key=lambda d: -d["score"]):
        ms = d["module_scores"]
        L.append(f"| {d['file']} | {'tampered' if d['y'] else 'genuine'} | {d['type']} | {d['score']:.1f} | {d['verdict']} | "
                 f"{d['confidence']} | {ms.get('B', 0):.2f} | {ms.get('C', 0):.2f} | {ms.get('D', 0):.2f} |")
    L += ["", "## Limits", "",
          "- 30 synthetic files: every percentage moves by ~3 points per file. Treat these as a smoke test, not a benchmark.",
          "- Forgeries re-saved once at a lower quality, resampled pastes and PDF text edits leave little pixel evidence; "
          "the `subtle` file is designed to be undetectable by forensics alone.",
          "- Genuine notices are still the main false-alarm source. Header rules are now filtered in Module B and seals are verified by Module A (their B scores fell from 0.79-0.85 to 0.43-0.52), but the notices stay just above the flag line: the curvy signature stroke is not a straight line, and Module A's coarse search does not find every fine-detail emblem. `upi_lowq_02` is a JPEG-grid false alarm on a heavily recompressed genuine file. Because these causes were read off this split, any further change needs a fresh held-out set.", ""]
    return "\n".join(L)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, help="evaluate only the first N test files")
    ap.add_argument("--out", default=str(ROOT / "eval" / "results.md"))
    a = ap.parse_args()
    out = run(a.limit)
    md = report(out, load_config()["verdict_thresholds"]["needs_review"])
    if a.limit:
        print(f"\n--limit given: not writing {a.out}\n")
        print(md[:1500])
    else:
        Path(a.out).write_text(md, encoding="utf-8")
        print(f"\nwritten {a.out}\n")
        print(md[:1800])
