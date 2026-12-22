"""Measure how pixel-identical copy-move pairs are: true clones (tune + dev labels) vs the pairs Module B
found on the genuine AIForge pages (repeated printed text).

For each pair: crop source and target, resize the source crop to the target size, then take the best
normalised cross-correlation (NCC) over a +-4 px shift search, on (a) the grey crops and (b) the high-pass
residual (grey minus its 3 px Gaussian blur). NCC near 1.0 = the same pixels; repeated glyphs are lower.

Usage: .venv\\Scripts\\python.exe scripts\\b_copymove_ncc.py [baseline.json]
Reads data/external/b_eval/<tag>.json (from scripts/b_eval.py) for the detector's pairs.
"""
import csv
import json
import re
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
AIF = ROOT / "data" / "external" / "aiforge" / "genuine"
SHIFT = 4


def crop(img, box):
    x, y, w, h = [int(v) for v in box]
    H, W = img.shape[:2]
    x0, y0 = max(x, 0), max(y, 0)
    x1, y1 = min(x + w, W), min(y + h, H)
    return img[y0:y1, x0:x1]


def best_ncc(tpl, target_img, tbox):
    """Best NCC of tpl placed inside target_img around tbox, over a +-SHIFT px search."""
    x, y, w, h = [int(v) for v in tbox]
    H, W = target_img.shape[:2]
    x0, y0 = max(x - SHIFT, 0), max(y - SHIFT, 0)
    x1, y1 = min(x + w + SHIFT, W), min(y + h + SHIFT, H)
    search = target_img[y0:y1, x0:x1]
    if search.shape[0] < tpl.shape[0] or search.shape[1] < tpl.shape[1] or tpl.std() < 1e-6:
        return float("nan")
    r = cv2.matchTemplate(search.astype(np.float32), tpl.astype(np.float32), cv2.TM_CCOEFF_NORMED)
    return float(np.nanmax(r))


def pair_scores(gray, src_box, dst_box):
    s = crop(gray, src_box)
    d = crop(gray, dst_box)
    if s.size == 0 or d.size == 0:
        return float("nan"), float("nan")
    s_r = cv2.resize(s, (d.shape[1], d.shape[0]), interpolation=cv2.INTER_AREA)
    ncc_grey = best_ncc(s_r, gray, dst_box)
    hp = gray.astype(np.float32) - cv2.GaussianBlur(gray.astype(np.float32), (0, 0), 3)
    s_hp = cv2.resize(crop(hp, src_box), (d.shape[1], d.shape[0]), interpolation=cv2.INTER_AREA)
    ncc_hp = best_ncc(s_hp, hp, dst_box)
    return ncc_grey, ncc_hp


def clones_from_labels():
    """True clones: tune/dev copy_move rows; source box from the notes ('source bbox=x y w h')."""
    out = []
    for r in csv.DictReader(open(ROOT / "data" / "labels.csv", encoding="utf-8")):
        if r["split"] not in ("tune", "dev") or r["tamper_type"] != "copy_move":
            continue
        dst = [int(v) for v in re.findall(r"\d+", r["bbox"])][:4]
        m = re.search(r"source bbox=(\d+)\D+(\d+)\D+(\d+)\D+(\d+)", r["notes"])
        if not m:
            print(f"  skip {r['file']}: no source bbox in notes")
            continue
        out.append((r["file"], ROOT / "data" / "synthetic" / r["file"], [int(v) for v in m.groups()], dst))
    return out


def detector_pairs(baseline: Path):
    """Copy-move pairs Module B reported on genuine AIForge pages: (file, path, src_box, dst_box)."""
    out = []
    for r in json.loads(baseline.read_text(encoding="utf-8")):
        if r["split"] != "aiforge_genuine":
            continue
        by_id = {f["id"]: f for f in r["findings"]}
        for f in r["findings"]:
            if f["type"] != "copy_move" or f["score"] <= 0 or not f["bbox"]:
                continue
            src = next((g for g in r["findings"] if g["type"] == "copy_move_source"
                        and re.search(rf"\(finding {f['id']}\)", g["reason"])), None)
            if src and src["bbox"]:
                out.append((r["name"], AIF / r["name"], src["bbox"], f["bbox"]))
    return out


def summary(name, vals):
    v = np.array([x for x in vals if not np.isnan(x)])
    if v.size == 0:
        return f"{name}: no pairs"
    return f"{name}: n={v.size} min={v.min():.3f} median={np.median(v):.3f} max={v.max():.3f}"


def main():
    baseline = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data" / "external" / "b_eval" / "baseline.json"
    clones = clones_from_labels()
    genuine = detector_pairs(baseline)
    print(f"true clones (tune+dev labels): {len(clones)}; genuine detector pairs (AIForge): {len(genuine)}\n")
    res = {"clone": [], "genuine": []}
    for label, group in (("clone", clones), ("genuine", genuine)):
        for name, path, src, dst in group:
            img = cv2.imread(str(path), cv2.IMREAD_COLOR)
            if img is None:
                print(f"  cannot read {path}")
                continue
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            g, h = pair_scores(gray, src, dst)
            res[label].append((name, src, dst, g, h))
            print(f"  {label:8s} {name:24s} src={src} dst={dst}  NCC grey={g:.3f}  NCC highpass={h:.3f}")
    print()
    for label in ("clone", "genuine"):
        print(summary(f"{label} NCC grey    ", [x[3] for x in res[label]]))
        print(summary(f"{label} NCC highpass", [x[4] for x in res[label]]))
    if res["clone"] and res["genuine"]:
        cg = np.array([x[3] for x in res["clone"]]); gg = np.array([x[3] for x in res["genuine"]])
        ch = np.array([x[4] for x in res["clone"]]); gh = np.array([x[4] for x in res["genuine"]])
        print(f"\ngrey separation: clone min {np.nanmin(cg):.3f} vs genuine max {np.nanmax(gg):.3f} -> "
              f"{'CLEAR' if np.nanmin(cg) > np.nanmax(gg) else 'OVERLAP'}")
        print(f"highpass separation: clone min {np.nanmin(ch):.3f} vs genuine max {np.nanmax(gh):.3f} -> "
              f"{'CLEAR' if np.nanmin(ch) > np.nanmax(gh) else 'OVERLAP'}")


if __name__ == "__main__":
    main()
