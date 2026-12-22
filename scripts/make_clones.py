"""Make 30 synthetic copy-move clones on genuine AIForge pages (seed 7) for measuring the detector.

Each clone copies a text-bearing region of a page to another place on the same page.
  exact : 10 PNG, pixels copied as they are
  jpeg  : 10 JPEG at quality 85 after the copy
  scaled: 10 source patches scaled by 0.9-1.1, pasted, then re-saved as JPEG quality 85
Writes images and data/external/clones/manifest.json (true source and target boxes, x y w h).
Usage: .venv\\Scripts\\python.exe scripts\\make_clones.py
"""
import json
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "data" / "external" / "aiforge" / "genuine"
OUT = ROOT / "data" / "external" / "clones"
SEED = 7
PER_TYPE = 10


def ink(gray, box):
    x, y, w, h = box
    return float((gray[y:y + h, x:x + w] < 128).mean())


def pick_box(rng, gray, forbid=None):
    H, W = gray.shape
    for _ in range(2000):
        w = int(rng.integers(120, 300))
        h = int(rng.integers(30, 90))
        x = int(rng.integers(0, W - w))
        y = int(rng.integers(0, H - h))
        box = (x, y, w, h)
        if not (0.05 <= ink(gray, box) <= 0.4):
            continue
        if forbid is not None and not disjoint(box, forbid):
            continue
        return box
    raise RuntimeError("no suitable box found")


def disjoint(a, b):
    return a[0] + a[2] <= b[0] or b[0] + b[2] <= a[0] or a[1] + a[3] <= b[1] or b[1] + b[3] <= a[1]


def main():
    rng = np.random.default_rng(SEED)
    pages = sorted(GEN.glob("*.png"))
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = []
    for kind in ("exact", "jpeg", "scaled"):
        for i in range(1, PER_TYPE + 1):
            page = pages[int(rng.integers(0, len(pages)))]
            img = cv2.imread(str(page), cv2.IMREAD_COLOR)
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            src = pick_box(rng, gray)
            x, y, w, h = src
            patch = img[y:y + h, x:x + w].copy()
            scale = 1.0
            if kind == "scaled":
                scale = float(rng.uniform(0.9, 1.1))
                patch = cv2.resize(patch, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)
            pw, ph = patch.shape[1], patch.shape[0]
            dst = pick_box(rng, gray, forbid=src)
            dst = (dst[0], dst[1], pw, ph)
            if dst[0] + pw > img.shape[1] or dst[1] + ph > img.shape[0]:
                dst = (min(dst[0], img.shape[1] - pw), min(dst[1], img.shape[0] - ph), pw, ph)
            out = img.copy()
            dx, dy = dst[0], dst[1]
            out[dy:dy + ph, dx:dx + pw] = patch
            if kind == "exact":
                name = f"exact_{i:02d}.png"
                cv2.imwrite(str(OUT / name), out)
            else:
                name = f"{kind}_{i:02d}.jpg"
                cv2.imwrite(str(OUT / name), out, [cv2.IMWRITE_JPEG_QUALITY, 85])
            manifest.append({"file": name, "type": kind, "page": page.name, "scale": round(scale, 4),
                             "source_box": list(src), "target_box": list(dst)})
            print(f"{name:16s} page {page.name} source {src} -> target {dst} scale {scale:.3f}")
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(f"wrote {len(manifest)} clones to {OUT}")


if __name__ == "__main__":
    main()
