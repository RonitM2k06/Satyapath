from pathlib import Path

import cv2
import numpy as np
import pytest

from core import intake, pipeline, template
from core.models import Finding
from core.tamper import load_bgr
from db import store

SYN = Path(__file__).resolve().parents[1] / "data" / "synthetic"


def types(name):
    return [d["type"] for d in template.check_page(load_bgr(SYN / name))]


def test_ssim_identical_and_different():
    a = (np.random.default_rng(0).random((64, 64)) * 255).astype(np.uint8)
    assert template.ssim(a, a) == pytest.approx(1.0)
    assert template.ssim(a, 255 - a) < 0.2


def test_genuine_notice_emblem_is_verified():
    assert sorted(types("notice_genuine_01.jpg")) == ["emblem_verified", "seal_verified"]


def test_recoloured_emblem_is_flagged():
    assert "emblem_colour_mismatch" in types("notice_recolour_01.jpg")


def test_swapped_emblem_is_flagged_by_header_text():
    assert "emblem_issuer_mismatch" in types("notice_swap_02.jpg")


def test_certificate_stamp_is_verified_as_a_seal():
    assert types("cert_genuine_03.jpg") == ["seal_verified"]


def test_recoloured_seal_is_flagged():
    img = load_bgr(SYN / "cert_genuine_03.jpg")
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    hsv[380:580, 520:730, 0] = (hsv[380:580, 520:730, 0].astype(int) + 60) % 180      # rotate the stamp's hue
    out = [d["type"] for d in template.check_page(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR))]
    assert "seal_verified" not in out


def test_pages_without_emblems_get_no_findings():
    assert types("upi_genuine_02.jpg") == [] and types("chat_genuine_01.jpg") == []


def test_clip_branch_uses_injected_embedder_and_flags_low_cosine():
    img = load_bgr(SYN / "notice_genuine_01.jpg")
    calls = []

    def fake(x):
        calls.append(1)
        return np.array([1.0, 0, 0]) if len(calls) % 2 else np.array([0, 1.0, 0])
    out = [d["type"] for d in template.check_page(img, use_clip=True, embed=fake)]
    assert "emblem_embedding_mismatch" in out and "emblem_verified" not in out


def test_explain_away_only_noise_on_verified_emblem():
    conn = store.connect(":memory:")
    cid = store.create_case(conn, "t", "o")
    fid = conn.execute("INSERT INTO files (case_id, original_name, sha256, working_path) VALUES (?,?,?,?)", (cid, "x", "0", "x")).lastrowid
    store.add_finding(conn, Finding(fid, "A", "emblem_verified", 0.0, "v", 1, (100, 100, 100, 100)))
    on = store.add_finding(conn, Finding(fid, "B", "noise_inconsistency", 0.8, "n", 1, (105, 105, 90, 90)))
    off = store.add_finding(conn, Finding(fid, "B", "noise_inconsistency", 0.8, "n", 1, (400, 400, 90, 90)))
    cm = store.add_finding(conn, Finding(fid, "B", "copy_move", 0.9, "c", 1, (105, 105, 90, 90)))
    assert template.explain_away_noise(conn, fid) == 1
    assert store.get_finding(conn, on).score == 0 and "Explained by a verified" in store.get_finding(conn, on).reason
    assert store.get_finding(conn, off).score == 0.8 and store.get_finding(conn, cm).score == 0.9


def test_pipeline_runs_a_when_enabled_and_drops_false_alarm(tmp_path, monkeypatch):
    import core.config as C
    real = C.load_config

    def cfg(*a, **k):
        c = real(*a, **k)
        c["modules"]["A"]["enabled"] = True
        c.pop("fusion_model", None)
        return c
    for mod in ("core.pipeline", "core.fusion", "core.template"):
        monkeypatch.setattr(f"{mod}.load_config", cfg)
    conn = store.connect(":memory:")
    cid = store.create_case(conn, "t", "o")
    f = intake.ingest(cid, [SYN / "notice_genuine_01.jpg"], "o", conn=conn, workspace=tmp_path)[0]
    r = pipeline.analyse_case(cid, conn=conn)[0]
    assert "A" in r.module_scores and r.module_scores["A"] == 0.0
    emb = [x for x in store.list_findings(conn, f.file_id, "B") if x.bbox and abs(x.bbox[0] - 304) < 20 and abs(x.bbox[1] - 32) < 20]
    assert emb and all(x.score == 0 and "Explained by a verified" in x.reason for x in emb)   # the emblem's noise finding is explained away
    # (the header-rule finding elsewhere on the page is not Module A's business and stays)
