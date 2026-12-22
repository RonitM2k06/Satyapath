"""DIAGNOSIS ONLY: count how many candidates survive each stage of copy_move() on the DEV clones
(data/external/clones, 30 files) and on the genuine AIForge pages. Changes no detector code.

Stages (same order as core/tamper.py copy_move): keypoints -> matches after ratio test -> after min-distance ->
DBSCAN clusters -> clusters with >= CM_MIN_MATCHES RANSAC inliers -> then each geometric filter in turn.
A clone counts as found if some region overlaps its target and its pair overlaps its source (either order).

Usage: .venv\\Scripts\\python.exe scripts\\diagnose_copymove_stages.py
Writes: data/external/clones/stages.json
"""
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sklearn.cluster import DBSCAN  # noqa: E402

from core import tamper  # noqa: E402
from core.tamper import (CM_EPS, CM_MAX_ASPECT, CM_MAX_KP, CM_MIN_AREA_FRAC, CM_MIN_DIST,  # noqa: E402
                         CM_MIN_MATCHES, CM_MIN_SIDE, CM_PAD, CM_RATIO, CM_TEXT_H, _iou)

CLONES = ROOT / "data" / "external" / "clones"
AIF = ROOT / "data" / "external" / "aiforge" / "genuine"


def overlaps(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return max(ax, bx) < min(ax + aw, bx + bw) and max(ay, by) < min(ay + ah, by + bh)


def stages(img):
    H, W = img.shape[:2]
    c = {"keypoints": 0, "matches_ratio": 0, "matches_mindist": 0, "pairs_unique": 0, "clusters": 0,
         "clusters_inliers": 0, "after_size": 0, "after_area": 0, "after_iou": 0, "after_text": 0,
         "after_aspect": 0, "regions": []}
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    kps, des = cv2.SIFT_create(nfeatures=CM_MAX_KP).detectAndCompute(gray, None)
    if des is None:
        return c
    c["keypoints"] = len(kps)
    pairs = set()
    n_ratio = n_min = 0
    for ms in cv2.BFMatcher(cv2.NORM_L2).knnMatch(des, des, k=3):
        ms = [m for m in ms if m.trainIdx != m.queryIdx]
        if len(ms) < 2 or ms[0].distance >= CM_RATIO * ms[1].distance:
            continue
        n_ratio += 1
        a, b = kps[ms[0].queryIdx].pt, kps[ms[0].trainIdx].pt
        if np.hypot(a[0] - b[0], a[1] - b[1]) < CM_MIN_DIST:
            continue
        n_min += 1
        if (b[0], b[1]) < (a[0], a[1]):
            a, b = b, a
        pairs.add((round(a[0], 1), round(a[1], 1), round(b[0], 1), round(b[1], 1)))
    c["matches_ratio"], c["matches_mindist"], c["pairs_unique"] = n_ratio, n_min, len(pairs)
    if len(pairs) < CM_MIN_MATCHES:
        return c
    P = np.array(sorted(pairs), np.float32)
    labels = DBSCAN(eps=CM_EPS, min_samples=4).fit(P[:, 2:] - P[:, :2]).labels_
    c["clusters"] = int(len(set(labels) - {-1}))
    for lab in set(labels) - {-1}:
        cl = P[labels == lab]
        if len(cl) < CM_MIN_MATCHES:
            continue
        M, inl = cv2.estimateAffinePartial2D(np.ascontiguousarray(cl[:, :2]).reshape(-1, 1, 2),
                                             np.ascontiguousarray(cl[:, 2:]).reshape(-1, 1, 2),
                                             method=cv2.RANSAC, ransacReprojThreshold=4.0)
        if M is None:
            continue
        c_in = cl[inl.ravel().astype(bool)]
        if len(c_in) < CM_MIN_MATCHES:
            continue
        c["clusters_inliers"] += 1

        def box(pts):
            x0, y0 = np.maximum(pts.min(0) - CM_PAD, 0)
            x1, y1 = np.minimum(pts.max(0) + CM_PAD, [W, H])
            return int(x0), int(y0), int(x1 - x0), int(y1 - y0)
        src, dst = box(c_in[:, :2]), box(c_in[:, 2:])
        if min(src[2], src[3], dst[2], dst[3]) < CM_MIN_SIDE:
            continue
        c["after_size"] += 1
        if min(src[2] * src[3], dst[2] * dst[3]) < CM_MIN_AREA_FRAC * H * W:
            continue
        c["after_area"] += 1
        if _iou(src, dst) > 0:
            continue
        c["after_iou"] += 1
        dy = float(np.median(c_in[:, 3] - c_in[:, 1]))
        if abs(dy) <= 2 and max(src[3], dst[3]) < CM_TEXT_H:
            continue
        c["after_text"] += 1
        if max(dst[2], dst[3]) / max(min(dst[2], dst[3]), 1) > CM_MAX_ASPECT:
            continue
        c["after_aspect"] += 1
        c["regions"].append({"dst": list(dst), "src": list(src), "inliers": int(len(c_in))})
    return c


def found(regions, target, source):
    for r in regions:
        if (overlaps(r["dst"], target) and overlaps(r["src"], source)) or (overlaps(r["dst"], source) and overlaps(r["src"], target)):
            return True
    return False


def main():
    out = {"clones": [], "genuine": []}
    man = json.loads((CLONES / "manifest.json").read_text(encoding="utf-8"))
    for c in man:
        t = time.perf_counter()
        img = cv2.imread(str(CLONES / c["file"]), cv2.IMREAD_COLOR)
        s = stages(img)
        s.update({"name": c["file"], "type": c["type"], "found": found(s["regions"], c["target_box"], c["source_box"]),
                  "seconds": round(time.perf_counter() - t, 2)})
        out["clones"].append(s)
        print(f"clone {c['file']:14s} kp={s['keypoints']:5d} ratio={s['matches_ratio']:5d} pairs={s['pairs_unique']:5d} "
              f"clusters={s['clusters']:3d} inl={s['clusters_inliers']:3d} final={len(s['regions']):2d} found={s['found']} ({s['seconds']}s)",
              flush=True)
    for p in sorted(AIF.glob("*.png")):
        img = cv2.imread(str(p), cv2.IMREAD_COLOR)
        s = stages(img)
        s["name"] = p.name
        out["genuine"].append(s)
        print(f"genuine {p.name:14s} kp={s['keypoints']:5d} pairs={s['pairs_unique']:5d} clusters={s['clusters']:3d} "
              f"final={len(s['regions'])}", flush=True)
    (CLONES / "stages.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    fc = sum(s["found"] for s in out["clones"])
    print(f"\nclones found by the stage replay: {fc}/{len(out['clones'])}")
    fg = sum(len(s["regions"]) > 0 for s in out["genuine"])
    print(f"genuine pages with any final region: {fg}/{len(out['genuine'])}")
    tamper_ok = sum(len(tamper.copy_move(cv2.imread(str(CLONES / c['file']))).regions) > 0 for c in man[:3])
    print(f"sanity: copy_move() finds regions on the first 3 clones: {tamper_ok}/3")


if __name__ == "__main__":
    main()
