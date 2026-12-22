"""Try the installed models on your own pictures, with exactly the code of the app. Nothing leaves this computer.

  python test_pictures.py FOLDER             FOLDER has the subfolders real and fake (either may be missing)
"""
import os, sys
os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")
from pathlib import Path
import cv2, numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import deepfake as D

root = Path(sys.argv[1]); print("installed:", D.available()); N = {}
for kind in ("real", "fake"):
    for f in sorted(p for p in (root / kind).rglob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")):
        im = cv2.imdecode(np.fromfile(str(f), np.uint8), 1)
        if im is None: print("cannot read", f.name); continue
        r = D.check(im); tone, title, _ = D.conclude(r); N.setdefault(kind, []).append(tone)
        face = " ".join("/".join("-" if q[k] is None else f"{q[k]:.2f}" for k in ("photo", "score")) for q in r["faces"] or []) or "none"
        print(f"{kind}  {str(f.relative_to(root / kind))[:44]:44}  faces (photo/video model) {face:12}  newer AI {'-' if r['newer'] is None else format(r['newer'], '.2f')}  older AI {'-' if r['picture'] is None else format(r['picture'], '.2f')}  {title}", flush=True)
for k, v in N.items(): print(f"\n{k}: {len(v)} pictures. Flagged {v.count('bad')}, undecided {v.count('warn')}, no sign {v.count('ok')}", end="")
print()
