"""Find edited areas in a payment screenshot. Needs only numpy, opencv-python and onnxruntime (no PyTorch).

  python predict_upi.py shot.png                       one image
  python predict_upi.py folder --labels labels.csv     test on your own images (CSV columns: file,is_forged). Runs locally.
"""
import json, sys
from pathlib import Path
import cv2, numpy as np

def to_input(bgr):
    """BGR uint8 -> 4 x H x W float32: normalised RGB plus fine detail (the image minus its blur)."""
    f = bgr[..., ::-1].astype(np.float32) / 255.0; g = f.mean(axis=2); d = np.clip((g - cv2.GaussianBlur(g, (0, 0), 1.5)) * 8.0, -3, 3)
    x = (f - np.array([.485, .456, .406], np.float32)) / np.array([.229, .224, .225], np.float32)
    return np.concatenate([x.transpose(2, 0, 1), d[None]]).astype(np.float32)

def image_score(prob):
    """Strongest small patch (11 x 11 average), so a single edited digit still counts but one stray pixel does not."""
    return float(cv2.blur(prob.astype(np.float32), (11, 11)).max())

class Predictor:
    def __init__(s, onnx="upi_tamper.onnx", threshold=None):
        import onnxruntime as ort
        o = ort.SessionOptions(); o.intra_op_num_threads = 4; s.net = ort.InferenceSession(str(onnx), o, providers=["CPUExecutionProvider"])
        j = Path(onnx).with_suffix(".json"); s.threshold = threshold if threshold is not None else json.loads(j.read_text())["threshold"] if j.exists() else .5
    def prob(s, bgr):
        x = to_input(bgr); H, W = x.shape[1:]; pw = (32 - W % 32) % 32; out = np.zeros((H, W), np.float32); band, over, y = 1024, 128, 0
        while True:
            y1 = min(H, y + band); y0 = max(0, y1 - band); t = x[:, y0:y1]; ph = (32 - t.shape[1] % 32) % 32
            lo = s.net.run(None, {"x": np.pad(t, ((0, 0), (0, ph), (0, pw)), mode="edge")[None]})[0][0, 0]
            cut = 0 if y0 == 0 else over // 2; out[y0 + cut:y1] = (1 / (1 + np.exp(-np.clip(lo, -30, 30))))[cut:y1 - y0, :W]
            if y1 == H: return out
            y = y1 - over
    def predict(s, bgr):
        p = s.prob(bgr); m = (p > .5).astype(np.uint8); n, lab, st, _ = cv2.connectedComponentsWithStats(cv2.dilate(m, np.ones((9, 9), np.uint8)))
        bx = [[int(v) for v in st[i][:4]] + [round(float(p[lab == i].max()), 3)] for i in range(1, n) if st[i][4] >= 150]
        sc = image_score(p); return dict(score=sc, flagged=sc >= s.threshold, boxes=sorted(bx, key=lambda b: -b[4]), mask=m * 255)

if __name__ == "__main__":
    import argparse, csv
    ap = argparse.ArgumentParser(); ap.add_argument("path"); ap.add_argument("--model", default=str(Path(__file__).parent / "upi_tamper.onnx")); ap.add_argument("--labels"); a = ap.parse_args(); P = Predictor(a.model); p = Path(a.path)
    Y = {r["file"]: int(r["is_forged"]) for r in csv.DictReader(open(a.labels, encoding="utf-8-sig"))} if a.labels else {}
    fs = [p] if p.is_file() else sorted(f for f in p.iterdir() if f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")); C = {(0, 0): 0, (0, 1): 0, (1, 0): 0, (1, 1): 0}
    for f in fs:
        im = cv2.imdecode(np.fromfile(str(f), np.uint8), 1)
        if im is None: print("cannot read", f.name); continue
        r = P.predict(im); y = Y.get(f.name); print(f"{f.name}: score {r['score']:.3f} {'EDIT SUSPECTED' if r['flagged'] else 'no edit found'} {r['boxes'][:3]}" + (f"  [label: {'forged' if y else 'genuine'}]" if y is not None else ""))
        if y is not None: C[y, int(r["flagged"])] += 1
    if Y: print(f"\nforged found {C[1, 1]}/{C[1, 0] + C[1, 1]} | false alarms {C[0, 1]}/{C[0, 0] + C[0, 1]}")
