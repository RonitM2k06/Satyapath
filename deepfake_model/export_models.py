"""Download the two deepfake models once and save them where the app finds them: models/deepfake. Needs only torch, timm, onnx, onnxruntime.

  python export_models.py                 downloads about 1.3 GB

GenD (CLIP), MIT licence: https://github.com/yermandy/GenD           Community Forensics, MIT licence: https://github.com/JeongsooP/Community-Forensics
Sieve v0.14, MIT licence: https://github.com/Phineas1500/sieve-ai-image-detector (ready-made ONNX file, checked against its published SHA-256)
"""
import argparse, gc, hashlib, json, struct, time, urllib.request
from pathlib import Path
import numpy as np, torch, torch.nn as nn

URL = "https://huggingface.co/{}/resolve/main/model.safetensors"

def download(repo, f):
    """Continues after a break; safe to run again."""
    done = f.with_suffix(".done")
    if done.exists() and f.exists(): return f
    for attempt in range(8):
        have = f.stat().st_size if f.exists() else 0
        try:
            q = urllib.request.Request(URL.format(repo), headers={"User-Agent": "satyapath", **({"Range": f"bytes={have}-"} if have else {})})
            with urllib.request.urlopen(q, timeout=60) as r:
                if have and r.status != 206: have = 0
                total = have + int(r.headers["Content-Length"]); shown = 0
                with open(f, "ab" if have else "wb") as o:
                    while b := r.read(1 << 20):
                        o.write(b); have += len(b)
                        if time.time() - shown > 5: shown = time.time(); print(f"  {repo}: {have / 1e6:.0f} of {total / 1e6:.0f} MB", flush=True)
            if have == total: done.write_text("ok"); return f
        except urllib.error.HTTPError as e:
            if e.code == 416: done.write_text("ok"); return f
            print("  problem:", e, flush=True)
        except OSError as e: print("  connection problem, trying again:", e, flush=True)
        time.sleep(3)
    raise SystemExit("The download did not finish. Run the same command again; it continues where it stopped.")

SIEVE = "https://github.com/Phineas1500/sieve-ai-image-detector/releases/download/v0.14.0/w5810_best_fp16.onnx"
SIEVE_SHA = "8392faaf0191c339ed76cf68861b1f4fac15da67e8669fa222e3181c59b2d748"

def sieve(f):
    if f.exists(): print(f"{f.name} is already installed"); return
    print("downloading Sieve (44 MB)", flush=True); b = urllib.request.urlopen(SIEVE, timeout=60).read()
    if hashlib.sha256(b).hexdigest() != SIEVE_SHA: raise SystemExit("The Sieve file does not match its published checksum, so it was not installed. Run the command again.")
    f.write_bytes(b); print(f"saved {f}", flush=True)

def tensors(f):
    """Read a safetensors file (a JSON header, then raw numbers)."""
    T = {"F32": np.float32, "F16": np.float16, "I64": np.int64}
    with open(f, "rb") as h: n = struct.unpack("<Q", h.read(8))[0]; head = json.loads(h.read(n))
    raw = np.memmap(f, np.uint8, "r", offset=8 + n); out = {}
    for k, v in head.items():
        if k == "__metadata__": continue
        a, b = v["data_offsets"]; t = torch.from_numpy(np.frombuffer(raw[a:b], T[v["dtype"]]).reshape(v["shape"]).copy()); out[k] = t.float() if t.is_floating_point() else t
    return out

class Attn(nn.Module):
    def __init__(s, d, h): super().__init__(); s.h = h; s.k_proj, s.v_proj, s.q_proj, s.out_proj = (nn.Linear(d, d) for _ in range(4))
    def forward(s, x):
        B, N, D = x.shape; q, k, v = (f(x).reshape(B, N, s.h, D // s.h).transpose(1, 2) for f in (s.q_proj, s.k_proj, s.v_proj))
        return s.out_proj(((q @ k.transpose(-1, -2) * (D // s.h) ** -.5).softmax(-1) @ v).transpose(1, 2).reshape(B, N, D))
class Mlp(nn.Module):
    def __init__(s, d): super().__init__(); s.fc1, s.fc2 = nn.Linear(d, 4 * d), nn.Linear(4 * d, d)
    def forward(s, x): x = s.fc1(x); return s.fc2(x * torch.sigmoid(1.702 * x))
class Layer(nn.Module):
    def __init__(s, d, h): super().__init__(); s.self_attn, s.layer_norm1, s.mlp, s.layer_norm2 = Attn(d, h), nn.LayerNorm(d), Mlp(d), nn.LayerNorm(d)
    def forward(s, x): x = x + s.self_attn(s.layer_norm1(x)); return x + s.mlp(s.layer_norm2(x))
class Emb(nn.Module):
    def __init__(s, d, p, n): super().__init__(); s.class_embedding = nn.Parameter(torch.zeros(d)); s.patch_embedding = nn.Conv2d(3, d, p, p, bias=False); s.position_embedding = nn.Embedding(n, d)
    def forward(s, x): x = s.patch_embedding(x).flatten(2).transpose(1, 2); return torch.cat([s.class_embedding.expand(x.shape[0], 1, -1), x], 1) + s.position_embedding.weight
class Enc(nn.Module):
    def __init__(s, d, h, n): super().__init__(); s.layers = nn.ModuleList(Layer(d, h) for _ in range(n))
class Clip(nn.Module):
    """The image part of CLIP ViT-L/14, with the same weight names as in transformers."""
    def __init__(s, d=1024, h=16, n=24, p=14, size=224): super().__init__(); s.embeddings = Emb(d, p, (size // p) ** 2 + 1); s.pre_layrnorm = nn.LayerNorm(d); s.encoder = Enc(d, h, n); s.post_layernorm = nn.LayerNorm(d)
    def forward(s, x):
        x = s.pre_layrnorm(s.embeddings(x))
        for l in s.encoder.layers: x = l(x)
        return s.post_layernorm(x[:, 0])
class GenD(nn.Module):
    def __init__(s, **k): super().__init__(); s.vision = Clip(**k); s.linear = nn.Linear(k.get("d", 1024), 2)
    def forward(s, x): return s.linear(nn.functional.normalize(s.vision(x), dim=1))

def gend(t):
    with torch.device("meta"): m = GenD()
    P, L = "feature_extractor.vision_model.", "model.linear."
    w = {"vision." + k[len(P):]: v for k, v in t.items() if k.startswith(P) and not k.endswith("position_ids")} | {"linear." + k[len(L):]: v for k, v in t.items() if k.startswith(L)}
    m.load_state_dict(w, strict=True, assign=True); return m.eval()

def commfor(t):
    import timm
    m = timm.create_model("vit_small_patch16_384", pretrained=False, num_classes=1); m.load_state_dict({k.removeprefix("vit."): v for k, v in t.items()}, strict=True); return m.eval()

def export(m, size, f):
    import onnxruntime as ort
    x = torch.randn(1, 3, size, size); tmp = f.with_name("new_" + f.name)
    with torch.no_grad(): want = m(x).numpy(); torch.onnx.export(m, x, str(tmp), input_names=["x"], output_names=["y"], opset_version=17, dynamo=False)
    del m; gc.collect()
    s = ort.InferenceSession(str(tmp), providers=["CPUExecutionProvider"]); t = time.time(); d = float(np.abs(s.run(None, {"x": x.numpy()})[0] - want).max()); t = time.time() - t; del s
    if d > .01: raise SystemExit(f"{f.name}: the exported model differs from the original ({d:.4f}), so it was not installed.")
    tmp.replace(f); print(f"saved {f} ({f.stat().st_size / 1e6:.0f} MB), difference from the original {d:.5f}, {t:.1f} s per picture", flush=True)

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--cache", default=r"C:\satya_data\deepfake"); ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "models" / "deepfake")); a = ap.parse_args()
    C, O = Path(a.cache), Path(a.out); C.mkdir(parents=True, exist_ok=True); O.mkdir(parents=True, exist_ok=True)
    sieve(O / "ai_newer.onnx")
    for repo, name, make, size in (("OwensLab/commfor-model-384", "ai_picture", commfor, 384), ("yermandy/GenD_CLIP_L_14", "face_swap", gend, 224)):
        if (O / f"{name}.onnx").exists(): print(f"{name}.onnx is already installed"); continue
        print("downloading", repo, flush=True); export(make(tensors(download(repo, C / f"{name}.safetensors"))), size, O / f"{name}.onnx"); gc.collect()
    print("Finished. Restart the app and open Deepfake check.")
