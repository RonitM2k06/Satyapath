"""Save the voice detector where the app finds it: models/voice/voice.onnx. Run once, in the environment that runs check_voice.py.

  python export_voice.py
"""
import json, sys
from pathlib import Path
import numpy as np, torch
from transformers import AutoFeatureExtractor, AutoModelForAudioClassification

NAME = sys.argv[1] if len(sys.argv) > 1 else "Khon198/indictts-deepfake-detector"
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parents[1] / "models" / "voice"

class Net(torch.nn.Module):
    def __init__(s, m): super().__init__(); s.m = m
    def forward(s, x): return s.m(x).logits

fe = AutoFeatureExtractor.from_pretrained(NAME); net = Net(AutoModelForAudioClassification.from_pretrained(NAME, attn_implementation="eager").eval()); OUT.mkdir(parents=True, exist_ok=True)
x = fe([np.random.default_rng(0).normal(0, .1, 32000).astype(np.float32)], sampling_rate=16000, return_tensors="pt")["input_values"]
f = OUT / "voice.onnx"
with torch.no_grad():
    torch.onnx.export(net, x, str(f), input_names=["x"], output_names=["y"], opset_version=17, dynamo=False)
    want = net(x).numpy()
import onnxruntime as ort
d = float(np.abs(ort.InferenceSession(str(f), providers=["CPUExecutionProvider"]).run(None, {"x": x.numpy()})[0] - want).max())
if d > .01: f.unlink(); raise SystemExit(f"The exported model differs from the original ({d:.4f}); it was not saved.")
(OUT / "voice.json").write_text(json.dumps(dict(normalize=bool(getattr(fe, "do_normalize", False)), source=NAME)))
print(f"saved {f} ({f.stat().st_size / 1e6:.0f} MB); difference from the original {d:.5f}")
