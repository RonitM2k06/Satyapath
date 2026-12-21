"""Create the demo: wipe the DB and workspace (with --reset), make "Demo Case 01" with 10 curated synthetic files
and run the pipeline on them. Synthetic data only.  Usage: python scripts/demo_setup.py [--reset]"""
import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
cv2.setNumThreads(2)

from core import intake, pipeline  # noqa: E402
from core.config import load_config, resolve  # noqa: E402
from db import store  # noqa: E402

# A mix that tells the story: clear forgeries, a PDF edit, subtle ones, genuine files, and a genuine notice whose
# emblem the pixel detector dislikes (the officer rejects it in the demo).
DEMO_FILES = [
    "cert_copymove_03.jpg",     # cloned stamp (strong)
    "notice_swap_02.jpg",       # swapped emblem
    "notice_recolour_01.jpg",   # recoloured emblem + editor metadata
    "upi_edit_06.jpg",          # edited UPI screenshot
    "pdf_incremental_02.pdf",   # PDF edited after creation (incremental update)
    "chat_edit_02.jpg",         # chat screenshot saved by an image editor
    "cert_genuine_03.jpg",      # genuine
    "upi_genuine_02.jpg",       # genuine
    "pdf_genuine_03.pdf",       # genuine
    "notice_genuine_05.jpg",    # genuine notice that may raise a false alarm
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true", help="delete the configured DB and workspace first")
    a = ap.parse_args()
    cfg = load_config()
    db, ws = resolve(cfg["paths"]["db"]), resolve(cfg["paths"]["workspace"])
    if a.reset:
        for p in (db, Path(str(db) + "-wal"), Path(str(db) + "-shm")):
            p.unlink(missing_ok=True)
        if ws.exists() and ws.resolve().parent == ROOT:   # only ever remove <repo>/<workspace>
            shutil.rmtree(ws)
    conn = store.connect(db)
    officer = (cfg.get("auth", {}).get("accounts") or [{"name": "Demo Officer"}])[0]["name"]   # the officer demo account signs in as this
    cid = store.create_case(conn, "Demo Case 01", officer)
    print(f"free RAM {pipeline.free_ram_mb()} MB; case #{cid}")
    new = intake.ingest(cid, [ROOT / "data" / "synthetic" / n for n in DEMO_FILES], officer, conn=conn)
    print(f"ingested {len(new)} files")
    res = pipeline.analyse_case(cid, conn=conn, actor=officer,
                                progress=lambda d, t, m: print(f"[{d}/{t}] {m}", flush=True) if m.endswith("done") else None)
    print(f"\n{'file':<28}{'score':>6}  verdict")
    for r in sorted(res, key=lambda r: -r.score):
        print(f"{store.get_file(conn, r.file_id).original_name:<28}{r.score:>6.0f}  {r.verdict}")
    conn.close()


if __name__ == "__main__":
    main()
