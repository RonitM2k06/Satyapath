"""Add Hindi to the voice test data: small samples of real voices and clones, saved in the same form (16 kHz mono, at most 12 s).

  .venv\\Scripts\\python.exe voice_model\\fetch_hindi.py

Real: google/fleurs hi_in test (CC BY 4.0, people reading) and SilencioNetwork/indic-languages-speech (CC BY-NC 4.0, people talking on their own phones).
AI:   vdivyasharma/IndicSynth Hindi (CC BY-NC 4.0), voices copied from real speakers. Non-commercial use only.
"""
import io, random, tarfile, wave
from collections import Counter, defaultdict
from pathlib import Path
import sys
import numpy as np
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from core import voice

OUT = ROOT / "data" / "external" / "voice_indic" / "data" / "hindi.parquet"
MAX_S, N_REAL, N_AI = 12, 60, 40

def tidy(data):
    """Same format for every source, so that the file type cannot give the answer away. Long clips: the middle part."""
    x = voice.load(data); m = MAX_S * voice.RATE
    if len(x) > m: s = (len(x) - m) // 2; x = x[s:s + m]
    if len(x) < voice.RATE: return None
    b = io.BytesIO()
    with wave.open(b, "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(voice.RATE); w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return b.getvalue()

def fleurs(path, rng):
    with tarfile.open(path) as t:
        m = [x for x in t.getmembers() if x.name.endswith(".wav")]
        for x in rng.sample(m, min(N_REAL, len(m))): yield "FLEURS (reading)", 0, t.extractfile(x).read()

def phones(fs, files, rng):
    import pyarrow.parquet as pq
    seen = set()
    for f in files:
        with fs.open(f) as h:
            for r in pq.ParquetFile(h).read(columns=["audio", "speaker_id", "language"]).to_pylist():
                if str(r["language"]).lower().startswith("hi") and r["speaker_id"] not in seen: seen.add(r["speaker_id"]); yield "Silencio (phones)", 0, r["audio"]["bytes"]

def clones(fs, files, rng):
    import pyarrow.parquet as pq
    per = Counter()
    for f in files:
        with fs.open(f) as h:
            p = pq.ParquetFile(h); g = rng.randrange(p.num_row_groups); cols = p.schema_arrow.names; a, m = next(c for c in cols if c.lower() == "audio"), next(c for c in cols if "generative" in c.lower())
            rows = p.read_row_group(g, columns=[a, m]).to_pylist(); rng.shuffle(rows); took = Counter()
            for r in rows:
                k = str(r[m])
                if per[k] < N_AI and took[k] < 10: per[k] += 1; took[k] += 1; yield f"clone: {k}", 1, r[a]["bytes"]
        print(f"  {f.rsplit('/', 1)[-1]}: {dict(per)}", flush=True)

def save(items):
    import pyarrow as pa, pyarrow.parquet as pq
    d = defaultdict(list)
    for src, ai, data in items:
        try: w = tidy(data)
        except voice.VoiceError: w = None
        if w: d["language"].append("Hindi"); d["is_tts"].append(ai); d["source"].append(src); d["audio"].append({"bytes": w, "path": None})
    OUT.parent.mkdir(parents=True, exist_ok=True); tmp = OUT.with_suffix(".tmp"); pq.write_table(pa.table(dict(d)), tmp, row_group_size=20); tmp.replace(OUT)
    print("\nsaved", OUT); [print(f"  {s}: {n}") for s, n in sorted(Counter(d["source"]).items())]

def main():
    from huggingface_hub import HfFileSystem, hf_hub_download
    rng, fs = random.Random(0), HfFileSystem()
    print("real voices: FLEURS (about 250 MB)", flush=True); items = list(fleurs(hf_hub_download("google/fleurs", "data/hi_in/audio/test.tar.gz", repo_type="dataset"), rng))
    print("real voices: Silencio", flush=True); every = fs.glob("datasets/SilencioNetwork/indic-languages-speech/**/*.parquet"); items += list(phones(fs, [f for f in every if "hindi" in f.lower()] or every, rng))
    print("clones: IndicSynth, a small part of 12 files", flush=True); fl = sorted(fs.glob("datasets/vdivyasharma/IndicSynth/Hindi/*.parquet")); items += list(clones(fs, [fl[round(i * (len(fl) - 1) / 11)] for i in range(12)], rng))
    save(items)

if __name__ == "__main__": main()
