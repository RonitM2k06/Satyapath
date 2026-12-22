"""Pack the prepared receipts and the training scripts into ONE zip to train on another PC. Skips files that Windows blocks.

  python pack_receipts.py C:\\satya_data\\receipts C:\\satya_data\\receipt_training.zip
"""
import csv, io, os, sys, time, zipfile
from pathlib import Path
from prepare_aiforge import Stuck, guard

HOW = """RECEIPT MODEL: use the same Python environment as the UPI model. Wait until the UPI training has finished.
Open PowerShell in this folder and run (change the first path if .venv-train is somewhere else):

1. Quick trial:
   ..\\.venv-train\\Scripts\\python.exe train_upi.py --data receipts --out runs\\doc_trial --limit 200 --epochs 2 --workers 2
2. Full training (Ctrl+C stops it, the same line continues it):
   ..\\.venv-train\\Scripts\\python.exe train_upi.py --data receipts --out runs\\doc_small --workers 2

Send back from runs\\doc_small: upi_tamper.onnx, upi_tamper.json, val_results.md. Do not use --test.
Data: AIForge-Doc v1 by Scam.AI, CC BY-NC-SA 4.0, non-commercial research use only.
"""

def main():
    src, dst = Path(sys.argv[1]), Path(sys.argv[2]); here = Path(__file__).resolve().parent; t = time.time()
    rows = list(csv.DictReader(open(src / "labels.csv", encoding="utf-8"))); by = {}
    for r in rows: by.setdefault(r["source_id"], []).append(r)
    keep, lost = [], 0
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
        for n, rs in enumerate(by.values(), 1):            # a pair goes in whole or not at all
            try: got = [(f"receipts/{d}/{r[k]}", guard(Path.read_bytes, src / d / r[k])) for r in rs for d, k in (("images", "file"), ("masks", "mask"))]
            except Stuck as e: lost += 1; print(f"  file blocked, leaving this one out: {e}", flush=True); continue
            for name, b in got: z.writestr(name, b)
            keep += rs
            if n % 100 == 0: print(f"  packed {n}/{len(by)} ({time.time() - t:.0f}s)", flush=True)
        o = io.StringIO(newline=""); w = csv.DictWriter(o, rows[0].keys()); w.writeheader(); w.writerows(keep); z.writestr("receipts/labels.csv", o.getvalue())
        for f in ("train_upi.py", "predict_upi.py"): z.writestr(f, guard(Path.read_bytes, here / f))
        z.writestr("HOW_TO_TRAIN.txt", HOW)
    print(f"\ndone: {dst} ({dst.stat().st_size / 1e9:.2f} GB), {len(keep)} images, left out: {lost}", flush=True); os._exit(0)

if __name__ == "__main__": main()
