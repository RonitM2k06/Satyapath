"""Train a model that marks edited areas in UPI-style screenshots, on a local NVIDIA GPU (Windows or Linux).

  python train_upi.py --data D:/upi_synthetic            checks the setup, trains, picks a threshold, exports
  python train_upi.py --data D:/upi_synthetic --test     final test, run ONCE after training

Stop with Ctrl+C at any time and run the same command to continue. Everything is written to runs/upi/.
"""
import argparse, csv, json, os, random, time
from collections import defaultdict
from pathlib import Path
import cv2, numpy as np, torch
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset
import segmentation_models_pytorch as smp
from predict_upi import to_input, image_score          # the same preprocessing and scoring as the final app

cv2.setNumThreads(0)
CROP = 512

def imread(p, flag=cv2.IMREAD_COLOR): return cv2.imdecode(np.fromfile(str(p), np.uint8), flag)
def load_rows(d): return list(csv.DictReader(open(Path(d) / "labels.csv", encoding="utf-8")))
def boxes(r): return [tuple(map(int, b.split())) for b in r["box"].split("|") if b]

class Crops(Dataset):
    """Full-resolution crops. Unaltered images are often cropped at the place where their twin was edited, so the
    model cannot learn 'amounts are always edited'."""
    def __init__(s, root, rows, per=2, aug=True):
        s.root, s.rows, s.per, s.aug = Path(root), rows, per, aug
        s.twin = {r["source_id"]: r for r in rows if r["is_forged"] == "1"}
    def __len__(s): return len(s.rows)
    def __getitem__(s, i):
        r = s.rows[i]; im = imread(s.root / "images" / r["file"]); mk = (imread(s.root / "masks" / r["mask"], 0) > 127).astype(np.uint8)
        H, W = im.shape[:2]; t = s.twin.get(r["source_id"]); bx = boxes(t) if t else []
        if bx: k = W / int(t["width"]); bx = [tuple(v * k for v in b) for b in bx]
        X, Y = [], []
        for _ in range(s.per):
            z = random.uniform(.85, 1.15) if s.aug and random.random() < .25 else 1.0; c = int(CROP / z)
            if bx and random.random() < .7:
                x, y, w, h = random.choice(bx); cx, cy = x + w * random.random(), y + h * random.random()
                x0, y0 = int(cx - c * random.uniform(.15, .85)), int(cy - c * random.uniform(.15, .85))
            else: x0, y0 = random.randint(0, max(0, W - c)), random.randint(0, max(0, H - c))
            x0, y0 = min(max(0, x0), max(0, W - c)), min(max(0, y0), max(0, H - c))
            a, m = im[y0:y0 + c, x0:x0 + c], mk[y0:y0 + c, x0:x0 + c]
            if a.shape[:2] != (c, c):
                q = (0, c - a.shape[0], 0, c - a.shape[1]); a = cv2.copyMakeBorder(a, *q, cv2.BORDER_REPLICATE); m = cv2.copyMakeBorder(m, *q, cv2.BORDER_CONSTANT, value=0)
            if c != CROP: a = cv2.resize(a, (CROP, CROP), interpolation=cv2.INTER_AREA if c > CROP else cv2.INTER_CUBIC); m = cv2.resize(m, (CROP, CROP), interpolation=cv2.INTER_NEAREST)
            if s.aug:
                if random.random() < .35: a = cv2.imdecode(cv2.imencode(".jpg", a, [cv2.IMWRITE_JPEG_QUALITY, random.randint(55, 95)])[1], 1)
                if random.random() < .4: a = np.clip(a.astype(np.float32) * random.uniform(.85, 1.15) + random.uniform(-12, 12), 0, 255).astype(np.uint8)
                if random.random() < .1: a = 255 - a
            X.append(to_input(a)); Y.append(m[None].astype(np.float32))
        return torch.from_numpy(np.stack(X)), torch.from_numpy(np.stack(Y))

class Full(Dataset):
    def __init__(s, root, rows): s.root, s.rows = Path(root), rows
    def __len__(s): return len(s.rows)
    def __getitem__(s, i):
        r = s.rows[i]; return i, torch.from_numpy(to_input(imread(s.root / "images" / r["file"]))), torch.from_numpy(imread(s.root / "masks" / r["mask"], 0) > 127)

def loss_fn(lo, y):
    bce = F.binary_cross_entropy_with_logits(lo, y, reduction="none"); p = torch.sigmoid(lo); pt = p * y + (1 - p) * (1 - y)
    focal = ((1 - pt) ** 2 * bce * (y * 4 + 1)).mean(); inter = (p * y).sum()
    return 5 * focal + 1 - (2 * inter + 1) / (p.sum() + y.sum() + 1)

def make_model(weights="imagenet"): return smp.Unet("efficientnet-b0", encoder_weights=weights, in_channels=4, classes=1)

@torch.no_grad()
def infer(model, x, dev, amp):
    """One full image -> probability map. Processed in overlapping horizontal bands so 6 GB of GPU memory is enough."""
    H, W = x.shape[1:]; pw = (32 - W % 32) % 32; band, over = 1024, 128; out = torch.zeros(H, W); y = 0
    while True:
        y1 = min(H, y + band); y0 = max(0, y1 - band); t = x[:, y0:y1]; ph = (32 - t.shape[1] % 32) % 32
        t = F.pad(t[None].to(dev), (0, pw, 0, ph), mode="replicate")
        with torch.autocast(dev, enabled=amp): p = torch.sigmoid(model(t)[0, 0].float())
        cut = 0 if y0 == 0 else over // 2; out[y0 + cut:y1] = p[cut:y1 - y0, :W].cpu()
        if y1 == H: return out.numpy()
        y = y1 - over

def evaluate(model, root, rows, dev, amp, workers, keep=0):
    model.eval(); recs, shots = [], []
    for i, x, m in DataLoader(Full(root, rows), batch_size=None, shuffle=False, num_workers=workers):
        i = int(i); p = infer(model, x, dev, amp); m = m.numpy(); b = p > .5; r = rows[i]
        recs.append(dict(r, score=image_score(p), inter=int((b & m).sum()), union=int((b | m).sum())))
        if len(shots) < keep: shots.append((r, p))
    return recs, shots

def auc(rec):
    from sklearn.metrics import roc_auc_score
    y = [int(r["is_forged"]) for r in rec]; return float(roc_auc_score(y, [r["score"] for r in rec])) if len(set(y)) == 2 else float("nan")

def table(rec, thr):
    g = [r for r in rec if r["is_forged"] == "0"]; f = [r for r in rec if r["is_forged"] == "1"]; rate = lambda q: sum(r["score"] >= thr for r in q) / max(1, len(q))
    tp, fp = sum(r["score"] >= thr for r in f), sum(r["score"] >= thr for r in g)
    L = [f"| recall | {rate(f):.3f} ({tp}/{len(f)}) |", f"| precision | {tp / max(1, tp + fp):.3f} |", f"| false-alarm rate | {rate(g):.3f} ({fp}/{len(g)}) |", f"| AUC | {auc(rec):.3f} |",
         f"| mask IoU on forged images | {sum(r['inter'] for r in f) / max(1, sum(r['union'] for r in f)):.3f} |"]
    out = ["| metric | value |", "|---|---|", *L, "", "| group | forged found | false alarms |", "|---|---|---|"]
    for k in ("app", "method", "difficulty"):
        for v in sorted({r[k] for r in f}):
            ff, gg = [r for r in f if r[k] == v], [r for r in g if r[k] == v]
            out.append(f"| {k}: {v} | {rate(ff):.2f} ({len(ff)}) | {f'{rate(gg):.2f} ({len(gg)})' if k == 'app' else '-'} |")
    return "\n".join(out)

def sanity(a, rows, dev, amp):
    """Can the model memorise 20 images? If not, the setup is broken and hours of training would be wasted."""
    ids = list(dict.fromkeys(r["source_id"] for r in rows if r["split"] == "train"))[:10]; sub = [r for r in rows if r["source_id"] in ids]
    random.seed(0); ds = Crops(a.data, sub, per=2, aug=False); X, Y = zip(*[ds[i] for i in range(len(ds))]); X, Y = torch.cat(X), torch.cat(Y)
    model = make_model(a.weights).to(dev); opt = torch.optim.AdamW(model.parameters(), 1e-3); sc = torch.amp.GradScaler(dev, enabled=amp); model.train(); b = min(8, a.batch); dice = 0
    for it in range(a.sanity_steps):
        j = torch.randperm(len(X))[:b]; x, y = X[j].to(dev), Y[j].to(dev)
        with torch.autocast(dev, enabled=amp): lo = model(x)
        l = loss_fn(lo.float(), y); opt.zero_grad(); sc.scale(l).backward(); sc.step(opt); sc.update()
        with torch.no_grad(): q = (lo > 0).float(); dice = .9 * dice + .1 * float((2 * (q * y).sum() + 1) / (q.sum() + y.sum() + 1))
        if it % 50 == 0: print(f"  setup check step {it}: loss {float(l):.3f}, overlap {dice:.2f}", flush=True)
    print(f"  setup check finished: overlap {dice:.2f} (want above 0.70)", flush=True); return dice

def train(a, rows, dev, amp, out):
    tr, va = [r for r in rows if r["split"] == "train"], [r for r in rows if r["split"] == "val"]
    if a.limit: tr, va = tr[:a.limit], va[:max(8, a.limit // 2)]
    print(f"train {len(tr)} | val {len(va)} | batch {a.batch} crops | workers {a.workers} | device {dev}", flush=True)
    last = out / "last.pt"
    if not last.exists() and not a.skip_check and sanity(a, rows, dev, amp) < .7:
        raise SystemExit("STOP: the model cannot memorise 20 images, so the setup is broken. Send this output to Ronit.")
    model = make_model(a.weights if not last.exists() else None).to(dev); opt = torch.optim.AdamW(model.parameters(), a.lr, weight_decay=1e-4); sc = torch.amp.GradScaler(dev, enabled=amp)
    dl = DataLoader(Crops(a.data, tr), batch_size=max(1, a.batch // 2), shuffle=True, num_workers=a.workers, drop_last=len(tr) >= a.batch, pin_memory=dev == "cuda", persistent_workers=a.workers > 0)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, a.lr, total_steps=a.epochs * len(dl) + 1, pct_start=.1); ep0, best, bad = 0, -1, 0
    if last.exists():
        c = torch.load(last, map_location=dev, weights_only=False); model.load_state_dict(c["model"])
        if c["steps"] != a.epochs * len(dl): raise SystemExit("Settings changed since the last run. Use the same --epochs/--batch, or a new --out folder.")
        opt.load_state_dict(c["opt"]); sched.load_state_dict(c["sched"]); sc.load_state_dict(c["sc"]); ep0, best, bad = c["ep"] + 1, c["best"], c["bad"]; print(f"continuing from epoch {ep0 + 1}", flush=True)
    for ep in range(ep0, a.epochs):
        if bad >= a.patience: print("no improvement for a while: stopping early"); break
        model.train(); t = time.time(); tot = 0.0
        for n, (x, y) in enumerate(dl, 1):
            x, y = x.flatten(0, 1).to(dev, non_blocking=True), y.flatten(0, 1).to(dev, non_blocking=True)
            with torch.autocast(dev, enabled=amp): lo = model(x)
            l = loss_fn(lo.float(), y); opt.zero_grad(set_to_none=True); sc.scale(l).backward(); sc.unscale_(opt); torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0); sc.step(opt); sc.update(); sched.step(); tot += float(l.detach())
            if n % 50 == 0: print(f"  epoch {ep + 1} step {n}/{len(dl)} loss {tot / n:.3f} ({time.time() - t:.0f}s)", flush=True)
        rec, _ = evaluate(model, a.data, va, dev, amp, a.workers); s = auc(rec); bad = 0 if s > best else bad + 1
        if s > best: best = s; torch.save(model.state_dict(), out / "best.pt")
        torch.save(dict(model=model.state_dict(), opt=opt.state_dict(), sched=sched.state_dict(), sc=sc.state_dict(), ep=ep, best=best, bad=bad, steps=a.epochs * len(dl)), out / "last.tmp"); os.replace(out / "last.tmp", last)
        print(f"epoch {ep + 1}/{a.epochs}: loss {tot / len(dl):.3f}, val AUC {s:.3f} (best {best:.3f}), {(time.time() - t) / 60:.1f} min", flush=True)
    model.load_state_dict(torch.load(out / "best.pt", map_location=dev, weights_only=True)); rec, _ = evaluate(model, a.data, va, dev, amp, a.workers)
    thr = float(min(.99, np.quantile([r["score"] for r in rec if r["is_forged"] == "0"], .95) + 1e-4)); (out / "upi_tamper.json").write_text(json.dumps(dict(threshold=thr, trained_on="synthetic data only" if any(r["app"] == "SetuSample" for r in rows) else tr[0]["source"])))
    (out / "val_results.md").write_text(f"# Validation (used to choose the model and threshold)\n\nThreshold {thr:.4f}\n\n{table(rec, thr)}\n", encoding="utf-8"); print("\nVALIDATION\n" + table(rec, thr), flush=True); export(model, out, a, va)

def export(model, out, a, rows):
    model = model.to("cpu").float().eval(); f = out / "upi_tamper.onnx"
    torch.onnx.export(model, torch.zeros(1, 4, 256, 320), str(f), input_names=["x"], output_names=["y"], opset_version=17, dynamic_axes={"x": {2: "h", 3: "w"}, "y": {2: "h", 3: "w"}}, dynamo=False)
    from predict_upi import Predictor
    P = Predictor(f); d, t = 0.0, []
    for r in rows[:10]:
        im = imread(Path(a.data) / "images" / r["file"]); q = infer(model, torch.from_numpy(to_input(im)), "cpu", False); s = time.time(); z = P.predict(im); t.append(time.time() - s); d = max(d, abs(z["score"] - image_score(q)))
    print(f"\nexported {f} ({f.stat().st_size / 1e6:.0f} MB). ONNX vs PyTorch: largest score difference {d:.4f}; {np.mean(t):.1f}s per screenshot on CPU", flush=True)

def test(a, rows, dev, amp, out):
    res = out / "test_results.md"
    if res.exists() and not a.force: raise SystemExit(f"The test was already run: {res}. Running it again after changes would make the number meaningless.")
    model = make_model(None); model.load_state_dict(torch.load(out / "best.pt", map_location="cpu", weights_only=True)); model.to(dev); thr = json.loads((out / "upi_tamper.json").read_text())["threshold"]
    te = [r for r in rows if r["split"] == "test"]; te = te[:a.limit] if a.limit else te; rec, shots = evaluate(model, a.data, te, dev, amp, a.workers, keep=40)
    synth = any(r["app"] == "SetuSample" for r in te)
    res.write_text(f"# Test results ({'synthetic data only, ' if synth else ''}run once)\n\n{len(te)} images.{' SetuSample, PaisaDemo and line_replace were never seen in training.' if synth else ''}\n\n{table(rec, thr)}\n", encoding="utf-8")
    (out / "overlays").mkdir(exist_ok=True)
    for r, p in shots:
        im = imread(Path(a.data) / "images" / r["file"]); im[p > .5] = (im[p > .5] * .5 + np.array([0, 0, 255]) * .5).astype(np.uint8)
        for x, y, w, h in boxes(r): cv2.rectangle(im, (x - 4, y - 4), (x + w + 4, y + h + 4), (0, 200, 0), 3)
        cv2.imencode(".jpg", im)[1].tofile(str(out / "overlays" / f"{'forged' if r['is_forged'] == '1' else 'genuine'}_{Path(r['file']).stem}.jpg"))
    print(res.read_text(encoding="utf-8"))

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); A = ap.add_argument
    A("--data", required=True); A("--out", default="runs/upi"); A("--epochs", type=int, default=20); A("--batch", type=int, default=0, help="crops per step (0 = choose from GPU memory)"); A("--lr", type=float, default=6e-4)
    A("--workers", type=int, default=min(4, max(1, (os.cpu_count() or 2) // 2))); A("--patience", type=int, default=5); A("--limit", type=int, default=0, help="quick trial on N images"); A("--test", action="store_true"); A("--force", action="store_true")
    A("--weights", default="imagenet"); A("--sanity-steps", type=int, default=300); A("--skip-check", action="store_true"); A("--allow-cpu", action="store_true"); a = ap.parse_args(); a.weights = None if a.weights == "none" else a.weights
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    if dev == "cpu" and not a.allow_cpu: raise SystemExit("No NVIDIA GPU found by PyTorch. Install the CUDA build (see SETUP.txt). Training on a CPU would take days.")
    if not a.batch: a.batch = 8 if dev == "cpu" else max(4, int(torch.cuda.get_device_properties(0).total_memory / 2**30 // 2 * 4))
    if dev == "cuda": print("GPU:", torch.cuda.get_device_name(0), f"{torch.cuda.get_device_properties(0).total_memory / 2**30:.0f} GB")
    torch.manual_seed(0); random.seed(0); np.random.seed(0); out = Path(a.out); out.mkdir(parents=True, exist_ok=True); rows = load_rows(a.data); amp = dev == "cuda"
    test(a, rows, dev, amp, out) if a.test else train(a, rows, dev, amp, out)
