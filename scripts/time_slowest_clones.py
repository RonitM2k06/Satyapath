"""Time the full pipeline on the slowest clone files (temporary database and workspace)."""
import sys, time, tempfile, shutil
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import intake, pipeline
from db import store
names = sys.argv[1:] or ["jpeg_05.jpg", "scaled_02.jpg", "jpeg_01.jpg", "jpeg_02.jpg", "jpeg_06.jpg"]
tmp = Path(tempfile.mkdtemp(prefix="satyapath_speed_"))
conn = store.connect(str(tmp / "t.db")); cid = store.create_case(conn, "speed", "eval")
for n in names:
    t = time.perf_counter()
    f = intake.ingest(cid, [ROOT / "data/external/clones" / n], "eval", conn=conn, workspace=tmp / "ws")[0]
    r = pipeline.analyse_file(f.file_id, conn, "eval", pipeline.enabled_modules())
    print(f"{n:14s} total {time.perf_counter() - t:6.1f}s  score {r.score:6.2f}  incomplete-findings "
          f"{sum(x.type == 'check_incomplete' for x in store.list_findings(conn, f.file_id))}", flush=True)
conn.close(); shutil.rmtree(tmp, ignore_errors=True)
