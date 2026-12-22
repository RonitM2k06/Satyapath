"""Sweep copy-move constants on the DEV clones (region-level recall) and on genuine DEV pages (false regions).

A clone counts as found only if a copy_move region overlaps its target and its pair overlaps its source (either
order). Constants are changed in memory only; core/tamper.py is not edited.

Usage: .venv\\Scripts\\python.exe scripts\\sweep_copymove.py "CM_RATIO=0.6" "CM_RATIO=0.75" "CM_MAX_KP=0"
  (no arguments: the current constants)
"""
import csv
import json
import sys
import time
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import tamper  # noqa: E402

CLONES = ROOT / "data" / "external" / "clones"


def overlaps(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return max(ax, bx) < min(ax + aw, bx + bw) and max(ay, by) < min(ay + ah, by + bh)


def genuine_paths():
    paths = [ROOT / "data" / "external" / "aiforge" / "genuine" / p for p in
             json.loads(json.dumps(sorted(x.name for x in (ROOT / "data" / "external" / "aiforge" / "genuine").glob("*.png"))))]
    for r in csv.DictReader(open(ROOT / "data" / "labels.csv", encoding="utf-8")):
        if r["split"] in ("tune", "dev") and r["is_tampered"] == "0" and not r["file"].endswith(".pdf"):
            paths.append(ROOT / "data" / "synthetic" / r["file"])
    return paths


def apply(over):
    saved = {}
    for item in over:
        k, v = item.split("=")
        saved[k] = getattr(tamper, k)
        setattr(tamper, k, type(saved[k])(float(v)) if isinstance(saved[k], float) else int(float(v)))
    return saved


def restore(saved):
    for k, v in saved.items():
        setattr(tamper, k, v)


def main():
    over = sys.argv[1:]
    saved = apply(over)
    t0 = time.perf_counter()
    man = json.loads((CLONES / "manifest.json").read_text(encoding="utf-8"))
    found = {}
    secs = []
    for c in man:
        t = time.perf_counter()
        r = tamper.copy_move(cv2.imread(str(CLONES / c["file"]), cv2.IMREAD_COLOR))
        secs.append(time.perf_counter() - t)
        ok = any((overlaps(g.bbox, c["target_box"]) and overlaps(g.pair, c["source_box"])) or
                 (overlaps(g.bbox, c["source_box"]) and overlaps(g.pair, c["target_box"])) for g in r.regions)
        found.setdefault(c["type"], []).append(ok)
    false_regions = 0
    gen_files = 0
    for p in genuine_paths():
        img = cv2.imread(str(p), cv2.IMREAD_COLOR)
        if img is None:
            continue
        gen_files += 1
        r = tamper.copy_move(img)
        false_regions += len(r.regions) > 0
    restore(saved)
    tot = sum(sum(v) for v in found.values())
    per = " ".join(f"{k}={sum(v)}/{len(v)}" for k, v in sorted(found.items()))
    print(f"{' '.join(over) or 'current constants'}: clones found {tot}/30 ({per}); "
          f"genuine pages with a copy-move region {false_regions}/{gen_files}; "
          f"slowest clone {max(secs):.1f}s; total {time.perf_counter() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
