"""Final evaluation of the whole pipeline on the HELD-OUT set (data/heldout, freshly generated with a new seed; never used
for tuning or fitting). The tune and dev splits are reported too, labelled as such: the fusion model was fitted on them.

Flagged = fused score >= verdict_thresholds.needs_review (the file goes to the officer: "Needs review" or "Strong").
Reports precision, recall, F1, false-alarm rate, seconds per file, confusion matrix, recall per tamper type, and one
true positive / false alarm / miss with reasons; writes eval/results.md. Partial results go to eval/results.partial.json
every 5 files. Usage: python eval/evaluate.py [--limit N] [--out eval/results.md]
Per-file scores are not printed to the console (the held-out set must not be read while tuning).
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

import splits  # noqa: E402  (eval/ is on sys.path when run as a script)

SPLIT = "heldout"


def run(limit=None, split=SPLIT) -> list[dict]:
    rows, folder = splits.load(split)
    if limit:
        rows = rows[:limit]
    mods = pipeline.enabled_modules()
    conn = store.connect(":memory:")
    cid = store.create_case(conn, "eval-heldout", "eval")
    tmp = Path(tempfile.mkdtemp(prefix="satyapath_heldout_"))
    print(f"free RAM {pipeline.free_ram_mb()} MB; modules {mods}; {len(rows)} held-out files", flush=True)
    out = []
    for i, r in enumerate(rows, 1):
        f = intake.ingest(cid, [folder / r["file"]], "eval", conn=conn, workspace=tmp)[0]
        t = time.perf_counter()
        res = pipeline.analyse_file(f.file_id, conn, "eval", mods)
        dt = time.perf_counter() - t
        top = sorted((x for x in res.findings if x.score > 0), key=lambda x: -x.score)[:3]
        out.append({"file": r["file"], "kind": r["kind"], "y": int(r["is_tampered"]), "type": r["tamper_type"],
                    "score": res.score, "verdict": res.verdict, "confidence": res.confidence,
                    "module_scores": {k: round(v, 3) for k, v in res.module_scores.items()}, "seconds": round(dt, 2),
                    "top": [f"{x.module}:{x.type} ({x.score:.2f}) {x.reason[:110]}" for x in top], "notes": r["notes"][:140]})
        print(f"[{i}/{len(rows)}] done ({dt:.1f}s)", flush=True)
        if i % 5 == 0:
            (ROOT / "eval" / "results.partial.json").write_text(json.dumps(out, indent=1))
    (ROOT / "eval" / "results.partial.json").write_text(json.dumps(out, indent=1))
    return out


def split_metrics(split: str) -> str:
    """One-line metrics of a tuning split from the cached features (final code), scored with the fitted fusion model."""
    import json as _json
    from fit_fusion import flags
    data = _json.loads((ROOT / "eval" / f"features_{split}.json").read_text())
    tp, fn, fp, tn = flags(data)
    P = tp / (tp + fp) if tp + fp else 0.0
    R = tp / (tp + fn) if tp + fn else 0.0
    F = 2 * P * R / (P + R) if P + R else 0.0
    return f"| {split} | {len(data)} | {P:.2f} | {R:.2f} | {F:.2f} | {fp / (fp + tn):.2f} ({fp}/{fp + tn}) |"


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
    L = [f"# Satyapath evaluation: HELD-OUT set ({len(out)} files)", "",
         "Synthetic data only. The held-out set was generated afterwards with a new seed (`data/heldout/`, `data/heldout_labels.csv`) and "
         "was evaluated once, after every threshold, rule and the fusion model (fitted on tune + dev) were frozen. No individual held-out file was inspected while tuning.",
         f"A file counts as *flagged* when its fused score >= {thr:g} (verdicts \"Needs review\" and \"Strong signs of tampering\"). "
         "AI-assisted: an officer decides on every file.", "",
         "| metric | value |", "|---|---|",
         f"| precision | {P:.2f} ({len(tp)}/{len(tp) + len(fp)}) |", f"| recall | {R:.2f} ({len(tp)}/{len(tp) + len(fn)}) |",
         f"| F1 | {F:.2f} |", f"| false-alarm rate | {FAR:.2f} ({len(fp)}/{len(fp) + len(tn)} genuine files flagged) |",
         f"| seconds per file | {spf:.1f} (mean, modules {sorted(out[0]['module_scores'])}, CPU) |",
         f"| \"Strong signs\" verdicts | {len(strong)} files, of which {sum(d['y'] for d in strong)} truly tampered |", "",
         "## Tune and dev splits (for reference only)", "",
         "The fusion model was fitted on these 60 files and Module A/B rules were tuned on them, so these numbers are optimistic. "
         "`dev` is the former test split: it was inspected during development and is no longer held out.", "",
         "| split | files | precision | recall | F1 | false-alarm rate |", "|---|---|---|---|---|---|",
         split_metrics("tune"), split_metrics("dev"), "",
         "## Confusion matrix (held-out)", "", "| | flagged | not flagged |", "|---|---|---|",
         f"| tampered | {len(tp)} (TP) | {len(fn)} (FN) |", f"| genuine | {len(fp)} (FP) | {len(tn)} (TN) |", "",
         "## Recall per tamper type (held-out)", "", "| type | files | flagged | recall |", "|---|---|---|---|"]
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
          "- 40 synthetic files: every percentage moves by 2.5-5 points per file. Treat these as a smoke test, not a benchmark.",
          "- The held-out set comes from the same generator as tune and dev (same templates, fonts, emblems, forgery recipes), so it measures "
          "generalisation to new samples, not to real-world documents. Real accuracy is unknown.",
          "- Forgeries re-saved once at a lower quality, resampled pastes and PDF text edits leave little pixel evidence; "
          "the `subtle` files are designed to be undetectable by forensics alone.",
          "- Known gaps: chat/UPI text edits that leave no pixel or metadata trace; heavily recompressed genuine files can show a JPEG-grid anomaly.", ""]
    return "\n".join(L)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, help="evaluate only the first N files")
    ap.add_argument("--split", default=SPLIT, choices=["heldout", "dev"], help="dev is for dry runs of this script only")
    ap.add_argument("--out", default=str(ROOT / "eval" / "results.md"))
    a = ap.parse_args()
    out = run(a.limit, a.split)
    md = report(out, load_config()["verdict_thresholds"]["needs_review"])
    if a.limit or a.split != SPLIT:
        print(f"\n--limit/--split given: not writing {a.out}\n")
        print(md[:1500])
    else:
        Path(a.out).write_text(md, encoding="utf-8")
        print(f"\nwritten {a.out}\n")
        print(md[:1800])
