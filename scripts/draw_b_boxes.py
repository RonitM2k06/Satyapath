"""Draw Module B findings on the flagged GENUINE AIForge pages that Module B fired on.

Runs core.tamper.analyse (unchanged) on each genuine file scoring >= 40 in
data/external/aiforge/results_external.partial.json, in a temporary database and workspace, and saves
each page that has Module B findings with every finding box drawn and labelled, to
data/external/aiforge/b_boxes/. Read-only with respect to the project.

Usage: .venv\\Scripts\\python.exe scripts\\draw_b_boxes.py
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

cv2.setNumThreads(2)

from core import intake, tamper  # noqa: E402
from core.config import load_config  # noqa: E402
from db import store  # noqa: E402

AIF = ROOT / "data" / "external" / "aiforge"
OUT = AIF / "b_boxes"
THR = load_config()["verdict_thresholds"]["needs_review"]


def main() -> None:
    recs = json.loads((AIF / "results_external.partial.json").read_text(encoding="utf-8"))
    flagged = [r["name"] for r in recs if r["kind"] == "genuine" and r["score"] >= THR]
    print(f"genuine files scoring >= {THR}: {len(flagged)}")
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="satyapath_bbox_"))
    conn = store.connect(str(tmp / "b.db"))
    cid = store.create_case(conn, "diag-b-boxes", "diag")
    workspace = tmp / "workspace"
    workspace.mkdir()
    saved = []
    try:
        for name in flagged:
            f = intake.ingest(cid, [AIF / "genuine" / name], "diag", conn=conn, workspace=workspace)[0]
            tamper.analyse(f.file_id, conn=conn, actor="diag", save_heatmaps=False)
            boxes = [x for x in store.list_findings(conn, f.file_id, "B") if x.score > 0 and x.bbox]
            if not boxes:
                print(f"  {name}: no Module B findings, skipped")
                continue
            img = cv2.imread(str(AIF / "genuine" / name), cv2.IMREAD_COLOR)
            for i, x in enumerate(boxes, 1):
                bx, by, bw, bh = x.bbox
                cv2.rectangle(img, (bx, by), (bx + bw, by + bh), (0, 0, 255), 3)
                label = f"{i} {x.type} {x.score:.2f}"
                (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.7, 2)
                ty = max(by, th + 4)
                cv2.rectangle(img, (bx, ty - th - 4), (bx + tw + 4, ty + 2), (0, 0, 255), -1)
                cv2.putText(img, label, (bx + 2, ty - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
            out = OUT / name
            cv2.imwrite(str(out), img)
            saved.append(name)
            print(f"  {name}: {len(boxes)} Module B finding(s) drawn -> {out}")
            for i, x in enumerate(boxes, 1):
                print(f"      {i}. {x.type} score {x.score:.3f} box {x.bbox}")
            # Clear this file's findings so the next file does not share state.
            store.clear_findings(conn, f.file_id)
    finally:
        conn.close()
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"saved {len(saved)} image(s) to {OUT}: {', '.join(saved)}")


if __name__ == "__main__":
    main()
