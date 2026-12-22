"""Train the detector for small, low-quality swapped faces on an NVIDIA GPU, using the Kaggle set manjilkarki/deepfake-and-real-images (from OpenForensics).

  python train_faces.py --trial        checks everything in a few minutes
  python train_faces.py                full training; Ctrl+C is safe, the same command continues after the last finished epoch

Nothing is unpacked: pictures are read from the zip into memory. The result is models/deepfake/face_small.onnx. The pictures in
data/external/deepfake_check are never trained on; near-copies of them are removed from the training pictures first.
"""
import argparse, json, random, sys, time, urllib.request, zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import cv2, numpy as np, torch, torch.nn.functional as F
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from core import deepfake as D
cv2.setNumThreads(0)
URL, SIZE, NET = "https://www.kaggle.com/api/v1/datasets/download/manjilkarki/deepfake-and-real-images", 224, "convnext_tiny.fb_in22k_ft_in1k"

def download(f):
    if f.exists() and zipfile.is_zipfile(f): return
    f.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(8):
        have = f.stat().st_size if f.exists() else 0
        try:
            q = urllib.request.Request(URL, headers={"User-Agent": "satyapath", **({"Range": f"bytes={have}-"} if have else {})})
            with urllib.request.urlopen(q, timeout=60) as r:
                if have and r.status != 206: have = 0
                if "html" in (r.headers.get("Content-Type") or ""): raise SystemExit(f"Kaggle wants a sign-in. Download the zip from the dataset page in your browser and save it as {f}")
                shown = 0
                with open(f, "ab" if have else "wb") as o:
                    while b := r.read(1 << 20):
                        o.write(b); have += len(b)
                        if time.time() - shown > 5: shown = time.time(); print(f"  downloaded {have / 1e6:.0f} MB", flush=True)
            if zipfile.is_zipfile(f): return
        except OSError as e: print("  connection problem, trying again:", e, flush=True)
        time.sleep(3)
    raise SystemExit(f"The download did not finish. Run it again, or download the zip from Kaggle in the browser and save it as {f}")

def split_label(n):
    p = [x.lower() for x in Path(n).parts[:-1]]
    s = next((k for k in ("train", "validation", "test") if k in p), None); y = 1 if "fake" in p else 0 if "real" in p else None
    return (s, y) if s and y is not None and n.lower().endswith((".jpg", ".jpeg", ".png")) else None

def load(z, names):
    """The compressed bytes of the pictures, in memory."""
    with zipfile.ZipFile(z) as q: return [q.read(n) for n in names]

def dec(b): return cv2.imdecode(np.frombuffer(b, np.uint8), 1)

def dhash(im):
    g = cv2.resize(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), (17, 16), interpolation=cv2.INTER_AREA); return (g[:, 1:] > g[:, :-1]).ravel()

def degrade(im, r):
    """What happens to a picture before it reaches an officer: made smaller, saved again, blurred, recoloured, noisy. Same odds for real and fake."""
    h, w = im.shape[:2]
    if r.random() < .8:
        k = r.uniform(.6, 1.); c = int(min(h, w) * k); x, y = r.randint(0, w - c), r.randint(0, h - c); im = im[y:y + c, x:x + c]
    if r.random() < .5: im = im[:, ::-1]
    if r.random() < .15: im = np.rot90(im, r.choice([1, 3]))
    im = np.ascontiguousarray(im)
    if r.random() < .45:
        s = max(48, int(im.shape[0] * r.uniform(.3, .9))); im = cv2.resize(im, (s, s), interpolation=r.choice([cv2.INTER_AREA, cv2.INTER_LINEAR]))
    if r.random() < .2: im = cv2.GaussianBlur(im, (0, 0), r.uniform(.4, 1.6))
    if r.random() < .5: im = np.clip(im.astype(np.float32) * [r.uniform(.8, 1.2) for _ in range(3)] + r.uniform(-20, 20), 0, 255).astype(np.uint8)
    if r.random() < .2: im = np.clip(im + np.random.default_rng(r.getrandbits(32)).normal(0, r.uniform(2, 14), im.shape), 0, 255).astype(np.uint8)
    if r.random() < .6: im = dec(cv2.imencode(".jpg", im, [1, r.randint(35, 95)])[1].tobytes())
    return im

def tensor(im):
    im = cv2.resize(im, (SIZE, SIZE), interpolation=cv2.INTER_AREA if im.shape[0] > SIZE else cv2.INTER_LINEAR)[..., ::-1]
    return ((im.astype(np.float32) / 255 - D.INET[0]) / D.INET[1]).transpose(2, 0, 1)

def batches(X, Y, n, seed=None, threads=8):
    """Prepared by threads in this process: no worker processes that each need their own memory."""
    ix = list(range(len(X)))
    if seed is not None: random.Random(seed).shuffle(ix)
    def one(i): im = dec(X[i]); return tensor(degrade(im, random.Random(f"{seed}-{i}")) if seed is not None else im)
    def make(j): return torch.from_numpy(np.stack([one(i) for i in j])), torch.tensor([Y[i] for i in j], dtype=torch.float32)
    jobs = [ix[k:k + n] for k in range(0, len(ix), n)]
    if seed is not None: jobs = [j for j in jobs if len(j) == n] or jobs
    with ThreadPoolExecutor(threads) as p:
        wait = [p.submit(make, j) for j in jobs[:threads * 2]]; k = len(wait)
        while wait:
            yield wait.pop(0).result()
            if k < len(jobs): wait.append(p.submit(make, jobs[k])); k += 1

@torch.no_grad()
def scores(m, X, dev, n=64):
    m.eval(); out = []
    for x, _ in batches(X, [0] * len(X), n):
        with torch.autocast(dev, enabled=dev == "cuda"): out.append(torch.sigmoid(m(x.to(dev)).float().view(-1)).cpu())
    return torch.cat(out).numpy()

def auc(s, y):
    s, y = np.asarray(s), np.asarray(y); r = np.empty(len(s)); r[np.argsort(s, kind="stable")] = np.arange(1, len(s) + 1); p = y.sum(); return float((r[y == 1].sum() - p * (p + 1) / 2) / max(p * (len(y) - p), 1))

def outside():
    """{group: [(name, picture)]}: pictures from other sources, never used for training or for choosing the cut-off."""
    E = ROOT / "data" / "external" / "deepfake_check"; G = {}
    def add(g, n, b): im = dec(b); G.setdefault(g, []).append((n, im)) if im is not None else None
    for z, g in (("photos.zip", "real: ordinary photos"), ("seven.zip", None)):
        if (E / z).exists():
            with zipfile.ZipFile(E / z) as q:
                for n in sorted(q.namelist()):
                    if n.lower().endswith((".jpg", ".png")): add(g or ("real: your pictures 1-3" if Path(n).stem in ("p1", "p2", "p3") else "fake: your pictures 4-8"), Path(n).name, q.read(n))
    if (E / "one8.png").exists(): add("fake: your pictures 4-8", "p8 (picture of 22:40)", (E / "one8.png").read_bytes())
    for k in ("real", "fake"):
        for f in sorted((E / "s" / k).glob("*.png")): add(f"{k}: video frames", f.name, f.read_bytes())
    return G

def report(m, dev, thr, only=None):
    L = []
    for g, items in outside().items():
        s, no = [], 0
        for n, im in items:
            f = [q for q in D.find_faces(im) if min(q["box"][2:]) >= D.MIN_FACE][:D.MAX_FACES]
            if not f: no += 1; continue
            v = float(scores(m, [cv2.imencode(".png", D.wide_crop(im, q["box"]))[1].tobytes() for q in f], dev).max()); s.append(v)
            if "your" in g: L.append(f"    {n}: {v:.2f}")
        L.append(f"  {g}: flagged {sum(v >= thr for v in s)} of {len(s)}, middle score {np.median(s) if s else 0:.2f}" + (f" ({no} without a large enough face)" if no else ""))
    return "\n".join(L)

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); A = ap.add_argument
    A("--zip", default=r"C:\satya_data\deepfake\deepfake_and_real.zip"); A("--out", default=r"C:\satya_data\runs\faces"); A("--images", type=int, default=60000); A("--epochs", type=int, default=5); A("--batch", type=int, default=48); A("--lr", type=float, default=2e-4)
    A("--trial", action="store_true"); A("--allow-cpu", action="store_true"); A("--no-pretrained", action="store_true"); a = ap.parse_args()
    import timm
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    if dev == "cpu" and not a.allow_cpu: raise SystemExit("PyTorch cannot find the NVIDIA GPU.")
    if a.trial: a.images, a.epochs, a.out = min(a.images, 3000), 1, a.out + "_trial"
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True); z = Path(a.zip); print("GPU:" if dev == "cuda" else "device:", torch.cuda.get_device_name(0) if dev == "cuda" else dev, flush=True)
    print("getting the dataset (about 1.8 GB the first time)", flush=True); download(z)
    S = {}
    with zipfile.ZipFile(z) as q:
        for n in q.namelist():
            t = split_label(n)
            if t: S.setdefault(t, []).append(n)
    print("found:", {f"{k[0]} {'fake' if k[1] else 'real'}": len(v) for k, v in S.items()}, flush=True)
    def take(s, n):
        X, Y = [], []
        for y in (0, 1): v = sorted(S[s, y]); random.Random(0).shuffle(v); X += v[:n // 2]; Y += [y] * len(v[:n // 2])
        return load(z, X), Y
    t0 = time.time(); X, Y = take("train", a.images); VX, VY = take("validation", 600 if a.trial else 4000); print(f"read {len(X)} training and {len(VX)} validation pictures into memory ({sum(map(len, X + VX)) / 1e6:.0f} MB) in {time.time() - t0:.0f} s", flush=True)
    H = [dhash(im) for v in outside().values() for _, im in v]
    if H:
        H = np.stack(H)
        def near(b): im = dec(b); return im is None or int((H != dhash(im)).sum(1).min()) <= 20
        with ThreadPoolExecutor(8) as p: bad = list(p.map(near, X, chunksize=64)); badv = list(p.map(near, VX, chunksize=64))
        X, Y = [x for x, b in zip(X, bad) if not b], [y for y, b in zip(Y, bad) if not b]; VX, VY = [x for x, b in zip(VX, badv) if not b], [y for y, b in zip(VY, badv) if not b]
        print(f"removed {sum(bad)} training and {sum(badv)} validation pictures that look like your test pictures", flush=True)
    last = out / "last.pt"; m = timm.create_model(NET, pretrained=not a.no_pretrained and not last.exists(), num_classes=1, drop_path_rate=.1).to(dev)
    opt = torch.optim.AdamW(m.parameters(), a.lr, weight_decay=.05); steps = max(1, len(X) // a.batch); sch = torch.optim.lr_scheduler.OneCycleLR(opt, a.lr, total_steps=a.epochs * steps + 1, pct_start=.1); sc = torch.amp.GradScaler(dev, enabled=dev == "cuda"); ep0, best = 0, -1
    if last.exists():
        s = torch.load(last, map_location=dev, weights_only=True)
        if s["steps"] != steps or s["epochs"] != a.epochs: raise SystemExit(f"{out} holds a run with other settings. Use another --out folder.")
        m.load_state_dict(s["m"]); opt.load_state_dict(s["o"]); sch.load_state_dict(s["s"]); sc.load_state_dict(s["c"]); ep0, best = s["ep"], s["best"]; print("continuing after epoch", ep0, flush=True)
    for ep in range(ep0, a.epochs):
        m.train(); t = time.time(); tot = 0
        for i, (x, y) in enumerate(batches(X, Y, a.batch, seed=ep), 1):
            with torch.autocast(dev, enabled=dev == "cuda"): lo = m(x.to(dev, non_blocking=True)).view(-1)
            l = F.binary_cross_entropy_with_logits(lo.float(), y.to(dev) * .95 + .025); opt.zero_grad(); sc.scale(l).backward(); sc.unscale_(opt); torch.nn.utils.clip_grad_norm_(m.parameters(), 1.); sc.step(opt); sc.update(); sch.step(); tot += float(l.detach())
            if i in (20,) or i % 200 == 0: print(f"  epoch {ep + 1}/{a.epochs}, step {i}/{steps}, loss {tot / i:.3f}, about {(time.time() - t) / i * (steps - i) / 60:.1f} min left in this epoch", flush=True)
        v = auc(scores(m, VX, dev), VY); best_now = v > best; best = max(best, v)
        if best_now: torch.save(m.state_dict(), out / "best.pt")
        torch.save(dict(m=m.state_dict(), o=opt.state_dict(), s=sch.state_dict(), c=sc.state_dict(), ep=ep + 1, best=best, steps=steps, epochs=a.epochs), out / "last.tmp"); (out / "last.tmp").replace(last); print(f"epoch {ep + 1}: loss {tot / steps:.3f}, validation AUC {v:.4f}, {(time.time() - t) / 60:.1f} min", flush=True)
    m.load_state_dict(torch.load(out / "best.pt", map_location=dev, weights_only=True)); s = scores(m, VX, dev); y = np.array(VY); thr = float(min(.99, np.quantile(s[y == 0], .98)))
    R = f"Cut-off {thr:.3f} (2% of real validation pictures are above it)\nValidation, same source as the training pictures: fakes found {np.mean(s[y == 1] >= thr):.1%}, AUC {auc(s, y):.4f}\nPictures from other sources (these matter more):\n{report(m, dev, thr)}\n"
    print("\n" + R, flush=True); (out / "results.md").write_text(R, encoding="utf-8")
    import onnxruntime as ort
    m = m.cpu().float().eval(); x = torch.randn(1, 3, SIZE, SIZE); f = out / "face_small.onnx"
    with torch.no_grad(): torch.onnx.export(m, x, str(f), input_names=["x"], output_names=["y"], opset_version=17, dynamo=False); d = float(np.abs(ort.InferenceSession(str(f), providers=["CPUExecutionProvider"]).run(None, {"x": x.numpy()})[0] - m(x).numpy()).max())
    (out / "face_small.json").write_text(json.dumps(dict(threshold=thr))); print(f"saved {f} (difference from the original {d:.5f}). Paste the results above; the model goes into the app only if they are good.")
