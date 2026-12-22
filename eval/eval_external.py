"""Run the Satyapath pipeline on the external AIForge-Doc v1 sample (data/external/aiforge).

Built on the same functions as eval/evaluate.py: intake.ingest -> pipeline.analyse_file -> store.list_findings.
Runs one file at a time against a TEMPORARY database and workspace (never data/satyapath.db); both are
deleted at the end. Flagged = fused score >= verdict_thresholds.needs_review (40 in config.yaml).

These are AI-inpainted forgeries (Gemini 2.5 Flash Image / Ideogram v2 Edit), not the synthetic data the
pipeline was tuned on. Nothing here is fitted or tuned: config.yaml, fusion weights and core/ are untouched.

Usage: python eval/eval_external.py   (run scripts/fetch_aiforge.py first)
Writes: eval/results_external.md; partial results every 5 files to data/external/aiforge/results_external.partial.json
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

cv2.setNumThreads(2)

from core import intake, pipeline  # noqa: E402
from core.config import load_config  # noqa: E402
from db import store  # noqa: E402

DATASET = "Scam-AI/AIForge-Doc-v1"
SEED = 42
AIF = ROOT / "data" / "external" / "aiforge"
PARTIAL = AIF / "results_external.partial.json"
OUT_MD = ROOT / "eval" / "results_external.md"
THR = load_config()["verdict_thresholds"]["needs_review"]


def load_rows() -> list[dict]:
    """Forged file and its paired authentic page, per sampled name; labels from metadata.jsonl."""
    names = (AIF / "sample_names.txt").read_text(encoding="utf-8").split()
    meta = {}
    for line in (AIF / "metadata.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            meta[r["new_id"]] = r
    rows = []
    for n in names:
        m = meta.get(Path(n).stem, {})
        base = {"name": n, "tool": m.get("assigned_tool", ""), "field": m.get("field_name", ""),
                "doc": m.get("source_dataset", ""), "gray": m.get("authentic_grayscale")}
        rows.append({**base, "kind": "forged", "y": 1, "path": AIF / "forged" / n, "mask": AIF / "masks" / n})
        rows.append({**base, "kind": "genuine", "y": 0, "path": AIF / "genuine" / n, "mask": None})
    return rows


def mask_rect(path: Path) -> tuple[int, int, int, int] | None:
    """Bounding rectangle (x, y, w, h) of the mask's edited region (mask pixels > 127)."""
    m = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    ys, xs = np.nonzero(m > 127)
    if xs.size == 0:
        return None
    return (int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1))


def overlaps(a, b) -> bool:
    """True when two (x, y, w, h) rectangles share at least one pixel."""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return max(ax, bx) < min(ax + aw, bx + bw) and max(ay, by) < min(ay + ah, by + bh)


def metrics(recs: list[dict]) -> dict:
    forged = [r for r in recs if r["y"]]
    genuine = [r for r in recs if not r["y"]]
    tp = sum(r["flagged"] for r in forged)
    fn = len(forged) - tp
    fp = sum(r["flagged"] for r in genuine)
    tn = len(genuine) - fp
    out = {"forged_total": len(forged), "forged_flagged": tp, "genuine_total": len(genuine), "genuine_flagged": fp,
           "recall": tp / len(forged) if forged else 0.0,
           "precision": tp / (tp + fp) if tp + fp else 0.0,
           "false_alarm_rate": fp / (fp + tn) if fp + tn else 0.0,
           "mean_seconds": sum(r["seconds"] for r in recs) / max(1, len(recs))}
    out["hits_by_module"] = {m: sum(r["module_hit"][m] for r in forged) for m in "ABCD"}
    out["hits_by_module_genuine"] = {m: sum(r["module_hit"][m] for r in genuine) for m in "ABCD"}
    out["box_overlap"] = sum(r.get("box_overlap", False) for r in forged)
    return out


def write_md(recs: list[dict], m: dict, modules: list[str]) -> str:
    misses = sorted([r for r in recs if r["y"] and not r["flagged"]], key=lambda r: r["score"])
    by_key = {(r["kind"], r["name"]): r["score"] for r in recs}
    pair_names = {r["name"] for r in recs}
    pair_gap = [abs(by_key[("forged", n)] - by_key[("genuine", n)]) for n in pair_names]
    close_pairs = sum(g < 0.5 for g in pair_gap)
    L = [f"# Satyapath on an external dataset: AIForge-Doc v1 sample", "",
         f"- **Dataset:** `{DATASET}` (CC BY-NC-SA 4.0, non-commercial; gated, accessed with the user's HF login)",
         f"- **Sample:** {m['forged_total']} forged test images + {m['genuine_total']} genuine pages",
         f"- **Seed:** {SEED} (`random.Random({SEED}).sample` over the sorted `TestingSet/images` list)",
         "- **Genuine pages:** the `TestingSet/authentic/` page with the same file name as each sampled forgery "
         "(pixel-identical outside the mask)",
         "- **Forgery type:** these are **AI-inpainted forgeries** (one field rewritten by Gemini 2.5 Flash Image or "
         "Ideogram v2 Edit and pasted back). They are not the synthetic forgeries the pipeline was built and tuned on.",
         f"- **Flag rule:** fused score >= {THR} (`verdict_thresholds.needs_review`). Modules run: {modules}.",
         "- **Nothing tuned:** `core/`, `db/`, `app/`, `config.yaml` and the fusion weights are unchanged for this run. "
         "Results are read as they are.", "",
         "## Results", "",
         "| metric | value |", "|---|---|",
         f"| forged files flagged (score >= {THR}) | **{m['forged_flagged']} / {m['forged_total']}** ({m['recall']:.0%}) |",
         f"| precision | {m['precision']:.2f} ({m['forged_flagged']}/{m['forged_flagged'] + m['genuine_flagged']}) |",
         f"| false-alarm rate | {m['false_alarm_rate']:.2f} ({m['genuine_flagged']}/{m['genuine_total']} genuine flagged) |",
         f"| files where a finding box overlaps the mask | {m['box_overlap']} / {m['forged_total']} |",
         f"| average seconds per file | {m['mean_seconds']:.1f} (CPU, all {len(recs)} files) |", "",
         "## Hits per module (forged files)", "",
         f"A module counts as a hit when its own score >= {THR / 100:.2f} (0-1 scale). This is an illustrative cut-off, "
         "not one fitted on any data.", "",
         "| module | forged hits | genuine hits (false alarms) |", "|---|---|---|"]
    for mod in "ABCD":
        L.append(f"| {mod} | {m['hits_by_module'][mod]} / {m['forged_total']} | {m['hits_by_module_genuine'][mod]} / {m['genuine_total']} |")
    L += ["", "## Forged files, all", "",
          "| file | field | tool | source | score | verdict | A | B | C | D | box overlaps mask |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in sorted([r for r in recs if r["y"]], key=lambda r: -r["score"]):
        ms = r["module_scores"]
        L.append(f"| {r['name']} | {r['field']} | {r['tool']} | {r['doc']} | {r['score']:.1f} | {r['verdict']} | "
                 f"{ms.get('A', 0):.2f} | {ms.get('B', 0):.2f} | {ms.get('C', 0):.2f} | {ms.get('D', 0):.2f} | "
                 f"{'yes' if r.get('box_overlap') else 'no'} |")
    L += ["", "## Missed forgeries (score below threshold)", ""]
    if not misses:
        L.append("None.")
    for r in misses:
        L.append(f"- `{r['name']}` ({r['field']}, {r['tool']}, {r['doc']}): score {r['score']:.1f}, modules {r['module_scores']}")
    L += ["", "## Limits", "",
          f"- {m['forged_total']} forged and {m['genuine_total']} genuine files: each file moves the rates by about "
          f"{100 / m['forged_total']:.0f} points. Treat these as a sample, not a benchmark.",
          f"- **Flags follow the page, not the edit.** For {close_pairs} of {len(pair_gap)} pairs, the forged page and its "
          "genuine twin (same page, same file name) score within 0.5 points of each other. The recall and the "
          "false-alarm rate are therefore the same effect: the pipeline flags or misses a page regardless of the edit.",
          "- The README warns that colour can give a forgery away: pure-greyscale authentic pages are in the dataset, "
          "and the forged versions never are. This run did not test greyscale-converted images, so it does not measure that shortcut.",
          "- The pipeline was built for Indian-style ID and government documents with emblems and seals. "
          "The AIForge documents are receipts (WildReceipt, CORD, SROIE) and forms (XFUND) in several languages. "
          "Module A (emblem verification) has nothing to match on most of these pages.",
          ""]
    return "\n".join(L)


def main() -> None:
    rows = load_rows()
    mods = pipeline.enabled_modules()
    tmp = Path(tempfile.mkdtemp(prefix="satyapath_ext_"))
    conn = store.connect(str(tmp / "ext.db"))
    cid = store.create_case(conn, "eval-aiforge-sample", "eval")
    workspace = tmp / "workspace"
    workspace.mkdir()
    print(f"AIForge-Doc sample: {len(rows)} files ({len(rows) // 2} forged + {len(rows) // 2} genuine), "
          f"seed {SEED}, modules {mods}, threshold {THR}; temp db/workspace {tmp}", flush=True)
    recs: list[dict] = []
    try:
        for i, row in enumerate(rows, 1):
            f = intake.ingest(cid, [row["path"]], "eval", conn=conn, workspace=workspace)[0]
            t = time.perf_counter()
            res = pipeline.analyse_file(f.file_id, conn, "eval", mods)
            dt = time.perf_counter() - t
            findings = store.list_findings(conn, f.file_id)
            rec = {k: row[k] for k in ("name", "kind", "y", "tool", "field", "doc", "gray")}
            rec.update({"score": round(res.score, 2), "verdict": res.verdict,
                        "flagged": res.score >= THR, "seconds": round(dt, 2),
                        "module_scores": {k: round(v, 3) for k, v in res.module_scores.items()},
                        "module_hit": {m: res.module_scores.get(m, 0.0) >= THR / 100 for m in "ABCD"}})
            if row["mask"] is not None:
                img = cv2.imread(str(row["path"]), cv2.IMREAD_GRAYSCALE)
                msk = cv2.imread(str(row["mask"]), cv2.IMREAD_GRAYSCALE)
                rect = mask_rect(row["mask"])
                rec["mask_rect"] = rect
                rec["size_match"] = img is not None and msk is not None and img.shape == msk.shape
                boxes = [(x.module, x.type, x.score, x.bbox) for x in findings if x.bbox and x.score > 0]
                rec["box_overlap"] = bool(rect) and any(overlaps(b[3], rect) for b in boxes)
                rec["overlapping_findings"] = [f"{b[0]}:{b[1]} ({b[2]:.2f})" for b in boxes if rect and overlaps(b[3], rect)]
            recs.append(rec)
            flag = "FLAG" if rec["flagged"] else "    "
            print(f"[{i:2d}/{len(rows)}] {flag} {row['kind']:7s} {row['name']}  score {rec['score']:6.2f}  "
                  f"{rec['verdict']}  ({dt:.1f}s)", flush=True)
            if i % 5 == 0:
                PARTIAL.write_text(json.dumps(recs, indent=1), encoding="utf-8")
                print(f"  partial results saved ({len(recs)} files) -> {PARTIAL}", flush=True)
        PARTIAL.write_text(json.dumps(recs, indent=1), encoding="utf-8")
    finally:
        conn.close()
        shutil.rmtree(tmp, ignore_errors=True)

    m = metrics(recs)
    OUT_MD.write_text(write_md(recs, m, mods), encoding="utf-8")
    print("\n=== summary ===")
    print(json.dumps(m, indent=1))
    print(f"torch loaded: {'torch' in sys.modules}")
    print(f"written {OUT_MD}")


if __name__ == "__main__":
    main()
