"""Compare the installed voice detectors on your own clips. Uses exactly the code of the app.

  .venv\\Scripts\\python.exe voice_model\\test_voices.py C:\\satya_data\\voice       (folders: real, fake; add --other for languages other than Hindi and English;
   add --noisy to mix in background noise and WhatsApp compression first)
"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import voice

def noisy(data):
    """Room-like noise 10 dB below the voice, then WhatsApp quality."""
    import io, wave, numpy as np
    sys.path.insert(0, str(Path(__file__).resolve().parent)); from test_indic import whatsapp
    x = voice.load(data); n = np.random.default_rng(0).normal(size=len(x)); F = np.fft.rfft(n); F /= np.sqrt(np.maximum(np.arange(len(F)), 20)); n = np.fft.irfft(F, len(x))
    x = x + n * np.sqrt((x ** 2).mean() / (n ** 2).mean() / 10); x = x / max(1, np.abs(x).max()); b = io.BytesIO()
    with wave.open(b, "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(voice.RATE); w.writeframes((x * 32767).astype("<i2").tobytes())
    return whatsapp(b.getvalue())

make = noisy if "--noisy" in sys.argv else bytes
root, have = Path(sys.argv[1]), voice.installed()
if not have: raise SystemExit(f"No detector found in {voice.DIR}")
res = {k: {"real": [], "fake": []} for k in have}
print(f"{'clip':<52}" + "".join(f"{voice.NAMES[k]:>20}" for k in have) + "\n(0 = sounds genuine, 1 = sounds AI-made, 0.50 = cut-off)")
for kind in ("real", "fake"):
    for f in sorted(p for p in (root / kind).glob("*") if p.suffix.lower().lstrip(".") in voice.TYPES):
        line, t = "", time.time()
        for k in have:
            try: v = voice.check(make(f.read_bytes()), k, hindi_english="--other" not in sys.argv); s = v["score"]
            except voice.VoiceError as e: s = None; print(f"  {f.name}: {e}")
            if s is not None: res[k][kind].append(s)
            line += f"{'-' if s is None else format(s, '.3f') + ' ' + v['level']:>20}"
        print(f"{(kind + '/' + f.name)[:51]:<52}{line}   ({time.time() - t:.1f}s)", flush=True)
print()
for k in have:
    R, F = res[k]["real"], res[k]["fake"]
    if R and F: print(f"{voice.NAMES[k]:<20} AI caught {sum(s >= .5 for s in F)}/{len(F)}   real wrongly flagged {sum(s >= .5 for s in R)}/{len(R)}   lowest AI {min(F):.3f}, highest real {max(R):.3f}")
