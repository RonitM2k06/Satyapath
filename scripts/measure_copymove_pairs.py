"""MEASURE ONLY (no detector change): for every copy-move pair the detector finds, warp the source onto the
target with the RANSAC similarity transform the detector already estimates, and compute the high-pass NCC
only in small patches around the inlier keypoints (not over the padded box).

Groups:
  a  tune + dev true clones (labels.csv; source box from the notes)
  b  the 30 new clones (data/external/clones/manifest.json), by type
  c  genuine repeated-text pairs: tune/dev genuine pages and AIForge genuine originals (no clones)
A detected pair 'matches' a true clone when one region overlaps the clone target and its pair overlaps the source
(either order). The pair-finding below copies copy_move() step for step and asserts its regions equal copy_move()'s.

Usage: .venv\\Scripts\\python.exe scripts\\measure_copymove_pairs.py
Writes: data/external/clones/pair_measure.json
"""
import csv
import json
import re
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import tamper  # noqa: E402
from core.tamper import (CM_EPS, CM_MAX_ASPECT, CM_MAX_KP, CM_MIN_AREA_FRAC, CM_MIN_DIST,  # noqa: E402
                         CM_MIN_MATCHES, CM_MIN_SIDE, CM_PAD, CM_RATIO, CM_TEXT_H, _iou)

PATCH = 10          # half-size of the NCC patch around each inlier keypoint
OUT = ROOT / "data" / "external" / "clones" / "pair_measure.json"


def overlaps(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return max(ax, bx) < min(ax + aw, bx + bw) and max(ay, by) < min(ay + ah, by + bh)


def detect_pairs(img):
    """copy_move() step for step, also returning the transform M and inlier pairs of each region.
    Returns [(region_box, src_box, M, inliers_src_xy, inliers_dst_xy)]."""
    from sklearn.cluster import DBSCAN
    H, W = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    kps, des = cv2.SIFT_create(nfeatures=CM_MAX_KP).detectAndCompute(gray, None)
    if des is None or len(kps) < CM_MIN_MATCHES * 2:
        return []
    pairs = set()
    for ms in cv2.BFMatcher(cv2.NORM_L2).knnMatch(des, des, k=3):
        ms = [m for m in ms if m.trainIdx != m.queryIdx]
        if len(ms) < 2 or ms[0].distance >= CM_RATIO * ms[1].distance:
            continue
        a, b = kps[ms[0].queryIdx].pt, kps[ms[0].trainIdx].pt
        if np.hypot(a[0] - b[0], a[1] - b[1]) < CM_MIN_DIST:
            continue
        if (b[0], b[1]) < (a[0], a[1]):
            a, b = b, a
        pairs.add((round(a[0], 1), round(a[1], 1), round(b[0], 1), round(b[1], 1)))
    if len(pairs) < CM_MIN_MATCHES:
        return []
    P = np.array(sorted(pairs), np.float32)
    labels = DBSCAN(eps=CM_EPS, min_samples=4).fit(P[:, 2:] - P[:, :2]).labels_
    out = []
    for lab in set(labels) - {-1}:
        c = P[labels == lab]
        if len(c) < CM_MIN_MATCHES:
            continue
        M, inl = cv2.estimateAffinePartial2D(np.ascontiguousarray(c[:, :2]).reshape(-1, 1, 2),
                                             np.ascontiguousarray(c[:, 2:]).reshape(-1, 1, 2),
                                             method=cv2.RANSAC, ransacReprojThreshold=4.0)
        if M is None:
            continue
        c_in = c[inl.ravel().astype(bool)]
        n_in = len(c_in)
        if n_in < CM_MIN_MATCHES:
            continue

        def box(pts):
            x0, y0 = np.maximum(pts.min(0) - CM_PAD, 0)
            x1, y1 = np.minimum(pts.max(0) + CM_PAD, [W, H])
            return int(x0), int(y0), int(x1 - x0), int(y1 - y0)
        src, dst = box(c_in[:, :2]), box(c_in[:, 2:])
        if min(src[2], src[3], dst[2], dst[3]) < CM_MIN_SIDE:
            continue
        if min(src[2] * src[3], dst[2] * dst[3]) < CM_MIN_AREA_FRAC * H * W:
            continue
        if _iou(src, dst) > 0:
            continue
        dy = float(np.median(c_in[:, 3] - c_in[:, 1]))
        if abs(dy) <= 2 and max(src[3], dst[3]) < CM_TEXT_H:
            continue
        if max(dst[2], dst[3]) / max(min(dst[2], dst[3]), 1) > CM_MAX_ASPECT:
            continue
        out.append((dst, src, M, c_in[:, :2], c_in[:, 2:]))
    return out


def inlier_ncc(gray, M, src_xy, dst_xy):
    """Median over inlier keypoints of the NCC between the target patch and the warped source patch."""
    hp = gray.astype(np.float32) - cv2.GaussianBlur(gray.astype(np.float32), (0, 0), 3)
    H, W = gray.shape
    warped = cv2.warpAffine(hp, M, (W, H), flags=cv2.INTER_LINEAR)     # source placed at target coordinates
    vals = []
    for x, y in dst_xy:
        x, y = int(round(x)), int(round(y))
        if x - PATCH < 0 or y - PATCH < 0 or x + PATCH >= W or y + PATCH >= H:
            continue
        a = hp[y - PATCH:y + PATCH + 1, x - PATCH:x + PATCH + 1]
        b = warped[y - PATCH:y + PATCH + 1, x - PATCH:x + PATCH + 1]
        a = a - a.mean()
        b = b - b.mean()
        den = np.sqrt((a * a).sum() * (b * b).sum())
        if den < 1e-6:
            continue                       # flat patch: no texture to compare
        vals.append(float((a * b).sum() / den))
    return float(np.median(vals)) if vals else float("nan")


def clone_items():
    items = []
    for r in csv.DictReader(open(ROOT / "data" / "labels.csv", encoding="utf-8")):
        if r["split"] not in ("tune", "dev") or r["tamper_type"] != "copy_move":
            continue
        dst = [int(v) for v in re.findall(r"\d+", r["bbox"])][:4]
        m = re.search(r"source bbox=(\d+)\D+(\d+)\D+(\d+)\D+(\d+)", r["notes"])
        if m:
            items.append({"group": "a", "type": "labelled_" + r["split"], "name": r["file"],
                          "path": ROOT / "data" / "synthetic" / r["file"],
                          "target": dst, "source": [int(v) for v in m.groups()]})
    for c in json.loads((ROOT / "data" / "external" / "clones" / "manifest.json").read_text(encoding="utf-8")):
        items.append({"group": "b", "type": c["type"], "name": c["file"], "path": ROOT / "data" / "external" / "clones" / c["file"],
                      "target": c["target_box"], "source": c["source_box"]})
    return items


def genuine_items():
    items = []
    for r in csv.DictReader(open(ROOT / "data" / "labels.csv", encoding="utf-8")):
        if r["split"] in ("tune", "dev") and r["is_tampered"] == "0":
            items.append({"group": "c", "type": "genuine_" + r["split"], "name": r["file"],
                          "path": ROOT / "data" / "synthetic" / r["file"]})
    for p in sorted((ROOT / "data" / "external" / "aiforge" / "genuine").glob("*.png")):
        items.append({"group": "c", "type": "aiforge_genuine", "name": p.name, "path": p})
    return items


def matches_clone(region, pair, item):
    t, s = item["target"], item["source"]
    return (overlaps(region, t) and overlaps(pair, s)) or (overlaps(region, s) and overlaps(pair, t))


def main():
    records = []
    items = clone_items() + genuine_items()
    print(f"clone items: {sum(i['group'] in 'ab' for i in items)}, genuine items: {sum(i['group'] == 'c' for i in items)}")
    for n, it in enumerate(items, 1):
        img = cv2.imread(str(it["path"]), cv2.IMREAD_COLOR)
        if img is None:
            print(f"  cannot read {it['path']}")
            continue
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        found = detect_pairs(img)
        # the reproduction must agree with the detector itself
        det = tamper.copy_move(img)
        assert sorted(tuple(r.bbox) for r in det.regions) == sorted(tuple(f[0]) for f in found), it["name"]
        for dst, src, M, s_xy, d_xy in found:
            rec = {k: it[k] for k in ("group", "type", "name")}
            rec.update({"region": list(dst), "pair": list(src), "inliers": len(d_xy),
                        "ncc": inlier_ncc(gray, M, s_xy, d_xy),
                        "clone": bool(it["group"] in "ab" and matches_clone(dst, src, it))})
            records.append(rec)
        if it["group"] in "ab":
            records.append({"group": it["group"], "type": it["type"], "name": it["name"], "detected": any(
                rec["name"] == it["name"] and rec["clone"] for rec in records)})
        print(f"[{n}/{len(items)}] {it['group']} {it['name']:24s} pairs={len(found)}", flush=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(records, indent=1), encoding="utf-8")
    report(records)


def dist(vals):
    v = np.array([x for x in vals if not np.isnan(x)])
    if v.size == 0:
        return "n=0"
    q = np.percentile(v, [0, 25, 50, 75, 100])
    return f"n={v.size} min={q[0]:.3f} q25={q[1]:.3f} median={q[2]:.3f} q75={q[3]:.3f} max={q[4]:.3f}"


def report(records):
    pair_recs = [r for r in records if "ncc" in r]
    det_recs = [r for r in records if "detected" in r]
    a = [r["ncc"] for r in pair_recs if r["group"] == "a" and r["clone"]]
    b_by = {}
    for r in pair_recs:
        if r["group"] == "b" and r["clone"]:
            b_by.setdefault(r["type"], []).append(r["ncc"])
    c = [r["ncc"] for r in pair_recs if r["group"] == "c"]
    print("\n(a) tune+dev true clones, detected pairs:", dist(a))
    for t, v in sorted(b_by.items()):
        print(f"(b) new clones {t}:", dist(v))
    print("(b) new clones all:", dist([x for v in b_by.values() for x in v]))
    print("(c) genuine repeated-text pairs (all genuine pages):", dist(c))
    for t in sorted({r["type"] for r in pair_recs if r["group"] == "c"}):
        print(f"    {t}:", dist([r["ncc"] for r in pair_recs if r["group"] == "c" and r["type"] == t]))
    print("\ndetection of the 30 new clones (copy_move finds the clone at all, any score):")
    for t in ("exact", "jpeg", "scaled"):
        rows = [r for r in det_recs if r["group"] == "b" and r["type"] == t]
        print(f"  {t}: {sum(r['detected'] for r in rows)}/{len(rows)}")
    rows = [r for r in det_recs if r["group"] == "a"]
    print(f"  tune+dev clones: {sum(r['detected'] for r in rows)}/{len(rows)}")
    print("\nthreshold table (keep = share of detected clone pairs with ncc >= t, remove = share of genuine pairs below t):")
    clone_all = a + [x for v in b_by.values() for x in v]
    clone_all = [x for x in clone_all if not np.isnan(x)]
    gen = [x for x in c if not np.isnan(x)]
    for t in (0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95):
        keep = np.mean([x >= t for x in clone_all]) if clone_all else 0
        rem = np.mean([x < t for x in gen]) if gen else 0
        print(f"  t={t:.2f}: keep {keep:.0%} of clone pairs, remove {rem:.0%} of genuine pairs")


if __name__ == "__main__":
    main()
