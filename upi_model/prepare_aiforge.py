"""Get AIForge-Doc v1 (AI-edited receipts and forms, CC BY-NC-SA 4.0, research use only) ready for train_upi.py.

  python prepare_aiforge.py            downloads the TRAINING pages (several GB; run again to continue) and prepares them
  python prepare_aiforge.py --pairs 1000   quicker: 1,000 receipt pairs only
  python prepare_aiforge.py --test     later, once: adds the locked TESTING pages for the final test

Every forged page has its untouched original, so each pair gives the same window twice: edited and not edited.
"""
import argparse, csv, json, os, random, threading, time
from collections import defaultdict
from pathlib import Path
import cv2, numpy as np

REPO = "Scam-AI/AIForge-Doc-v1"
BASE = Path(__file__).resolve().parents[1] / "data" / "external"
FIELDS = "file,mask,source_id,source,app,is_forged,fields_changed,method,difficulty,box,split,width,height,format".split(",")
TRAIN_WIN, EVAL_WIN = 900, 1600      # large scans (up to 35 megapixels) are cut to a window around the edited field

class Stuck(Exception): pass

def guard(fn, *args, wait=15):
    """Run a file operation, but give up after 15 s: on some PCs one file can block for ever (e.g. held by a virus scanner)."""
    box = []; t = threading.Thread(target=lambda: box.append(fn(*args)), daemon=True); t.start(); t.join(wait)
    if t.is_alive(): raise Stuck(str(args[0]))
    if not box: raise SystemExit(f"Could not read or write {args[0]}")
    return box[0]

def imread(p):
    try: return cv2.imdecode(np.fromfile(str(p), np.uint8), 1)
    except (OSError, cv2.error): return None

def imwrite(p, im): cv2.imencode(".png", im, [cv2.IMWRITE_PNG_COMPRESSION, 1])[1].tofile(str(p))

def window(H, W, box, size, rng):
    """A window of about size x size that holds the whole box, at a random position around it."""
    x0, y0, x1, y1 = box; w, h = min(W, max(size, x1 - x0 + 100)), min(H, max(size, y1 - y0 + 100))
    X = rng.randint(max(0, x1 - w), min(x0, W - w)); Y = rng.randint(max(0, y1 - h), min(y0, H - h)); return X, Y, w, h

def pick(raw, n):
    """n receipts (no forms, whose scans are much bigger), first those whose original is already on disk."""
    from huggingface_hub import hf_hub_download
    if not (raw / "metadata.jsonl").exists(): hf_hub_download(REPO, "metadata.jsonl", repo_type="dataset", local_dir=raw)
    recs = [r for r in map(json.loads, open(raw / "metadata.jsonl", encoding="utf-8")) if r["image"].startswith("TrainingSet") and r["source_dataset"] != "xfund"]
    random.Random(0).shuffle(recs); recs.sort(key=lambda r: not (raw / r["authentic"]).exists()); return recs[:n]

def download(raw, part, only=None):
    from huggingface_hub import snapshot_download
    want = [f for r in only for f in (r["image"], r["authentic"])] if only else [f"{part}/images/*", f"{part}/authentic/*"]
    if only: want = [f for f in want if not (raw / f).exists()]; print(f"{len(want)} files to download for {len(only)} pairs", flush=True)
    if only and not want: return
    for k in range(20):
        try: snapshot_download(REPO, repo_type="dataset", local_dir=raw, max_workers=8, allow_patterns=["metadata.jsonl", *want]); return
        except KeyboardInterrupt: raise
        except Exception as e:
            if any(s in str(e) for s in ("401", "403")): raise SystemExit(f"No access. Log in first with:  hf auth login\n{e}")
            print(f"download interrupted ({type(e).__name__}); continuing in 60 s", flush=True); time.sleep(60)
    raise SystemExit("The download keeps failing. Run the same command again later; finished files are kept.")

def main():
    ap = argparse.ArgumentParser(); A = ap.add_argument
    A("--raw", default=str(BASE / "aiforge_raw")); A("--out", default=str(BASE / "aiforge_prepared")); A("--test", action="store_true"); A("--no-download", action="store_true"); A("--pairs", type=int, default=0, help="use only this many training pairs (faster)"); a = ap.parse_args()
    raw, out = Path(a.raw), Path(a.out); part = "TestingSet" if a.test else "TrainingSet"
    only = pick(raw, a.pairs) if a.pairs and not a.test else None
    if only and a.out == ap.get_default("out"): out = out.with_name(out.name + "_small")      # has its own validation pages, so keep it apart
    if not a.no_download: download(raw, part, only)
    recs = [r for r in map(json.loads, open(raw / "metadata.jsonl", encoding="utf-8")) if r["image"].startswith(part)]
    if only: ids = {r["image"] for r in only}; recs = [r for r in recs if r["image"] in ids]
    if a.test:                                             # the 25 pages we already studied do not belong in a final test
        seen = BASE / "aiforge" / "sample_names.txt"; seen = set(seen.read_text().split()) if seen.exists() else set()
        recs = [r for r in recs if Path(r["image"]).name not in seen]
    # Validation: 8% of the pages of each source. Forgeries of the same page always stay on the same side.
    pages = defaultdict(set); [pages[r["source_dataset"]].add(r["page_sha256"]) for r in recs]; rng = random.Random(0); val = set()
    for s in sorted(pages): p = sorted(pages[s]); rng.shuffle(p); val |= set(p[:max(1, round(.08 * len(p)))])
    (out / "images").mkdir(parents=True, exist_ok=True); (out / "masks").mkdir(exist_ok=True); rows, extra, skipped, t = [], [], 0, time.time()
    for n, r in enumerate(recs, 1):
        stuck_at = len(rows), len(extra)
        try: f, g = guard(imread, raw / r["image"]), guard(imread, raw / r["authentic"])
        except Stuck as e: print(f"  file blocked, skipping this pair: {e}", flush=True); skipped += 1; continue
        if f is None or g is None or f.shape != g.shape: skipped += 1; continue
        if r["authentic_grayscale"]:                       # otherwise "has colour" would give the forged page away
            f, g = (cv2.cvtColor(cv2.cvtColor(v, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR) for v in (f, g))
        H, W = f.shape[:2]; x0, y0, x1, y1 = r["bbox_xyxy"]; box = (x0, y0, min(W, x1 + 1), min(H, y1 + 1)); split = "test" if a.test else "val" if r["page_sha256"] in val else "train"
        rng = random.Random(r["image"]); X, Y, w, h = window(H, W, box, TRAIN_WIN if split == "train" else EVAL_WIN, rng); b = (box[0] - X, box[1] - Y, box[2] - box[0], box[3] - box[1])
        sid = f"{'te' if a.test else 'tr'}{r['new_id']}"; area = b[2] * b[3]; size = "small field" if area < 2500 else "medium field" if area < 12000 else "large field"
        def add(img, tag, forged, dst, source_id):
            m = np.zeros(img.shape[:2], np.uint8)
            if forged: m[b[1]:b[1] + b[3], b[0]:b[0] + b[2]] = 255
            name = f"{sid}_{tag}.png"; guard(imwrite, out / "images" / name, img); guard(imwrite, out / "masks" / name, m)
            dst.append(dict(zip(FIELDS, (name, name, source_id, "aiforge-doc-v1", r["source_dataset"], int(forged), r["field_name"] if forged else "", r["assigned_tool"] if forged else "", size if forged else "",
                                         " ".join(map(str, b)) if forged else "", split, img.shape[1], img.shape[0], "png"))))
        try:
            add(f[Y:Y + h, X:X + w], "a", True, rows, sid); add(g[Y:Y + h, X:X + w], "b", False, rows, sid)
            if split == "train":                               # one more untouched area elsewhere, to teach what normal looks like
                X2, Y2 = rng.randint(0, W - min(W, TRAIN_WIN)), rng.randint(0, H - min(H, TRAIN_WIN)); add(g[Y2:Y2 + TRAIN_WIN, X2:X2 + TRAIN_WIN], "c", False, extra, sid + "c")
        except Stuck as e:
            del rows[stuck_at[0]:], extra[stuck_at[1]:]; skipped += 1; print(f"  file blocked, skipping this pair: {e}", flush=True)
        if n % 25 == 0: print(f"  prepared {n}/{len(recs)} ({time.time() - t:.0f}s)", flush=True)
    rows += extra; lab = out / "labels.csv"
    if a.test and lab.exists(): rows = [r for r in csv.DictReader(open(lab, encoding="utf-8")) if r["split"] != "test"] + rows
    with open(lab, "w", newline="", encoding="utf-8") as fh: wr = csv.DictWriter(fh, FIELDS); wr.writeheader(); wr.writerows(rows)
    c = defaultdict(int)
    for r in rows: c[r["split"], "forged" if str(r["is_forged"]) == "1" else "genuine"] += 1
    print(f"\ndone: {out}\n" + "\n".join(f"  {s} {k}: {v}" for (s, k), v in sorted(c.items())) + f"\n  pairs skipped (missing, unreadable or blocked): {skipped}", flush=True); os._exit(0)      # do not wait for a blocked file

if __name__ == "__main__": main()
