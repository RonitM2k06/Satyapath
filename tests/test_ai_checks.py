"""AI labels, trained edit detectors and voice check. The models are stand-ins: these tests check the plumbing, not accuracy."""
import io
import json
import wave
import zlib

import numpy as np
import pytest
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from core import ai_label, learned, voice

XMP = b"http://ns.adobe.com/xap/1.0/\x00<x Iptc4xmpExt:DigitalSourceType='http://cv.iptc.org/newscodes/digitalsourcetype/%s'/>"


def img(fmt="JPEG", **kw):
    b = io.BytesIO()
    Image.effect_noise((64, 64), 60).convert("RGB").save(b, fmt, **kw)
    return b.getvalue()


def with_app(marker, body):
    j = img()
    return j[:2] + bytes([0xFF, marker]) + (len(body) + 2).to_bytes(2, "big") + body + j[2:]


def png(**text):
    p = PngInfo()
    for k, v in text.items():
        p.add_text(k, v)
    return img("PNG", pnginfo=p)


def kinds(data):
    return [k for k, _ in ai_label.scan_bytes(data)]


def test_labels():
    assert kinds(with_app(0xE1, XMP % b"trainedAlgorithmicMedia")) == ["made"]
    assert kinds(with_app(0xE1, XMP % b"compositeWithTrainedAlgorithmicMedia")) == ["edited"]
    assert kinds(with_app(0xEB, b"JP..jumb c2pa claim")) == ["credentials"]
    assert kinds(png(parameters="a receipt\nSteps: 20, Sampler: Euler a, CFG scale: 7")) == ["made"]
    assert kinds(with_app(0xE1, b"Exif\0\0UNICODE\0" + "Steps: 20, Sampler: Euler".encode("utf-16-le"))) == ["made"]
    assert kinds(with_app(0xE1, b"Exif\0\0Software\0Midjourney v6")) == ["made"]


def test_no_false_labels():
    assert kinds(img()) == kinds(img("PNG")) == kinds(b"") == kinds(b"%PDF Midjourney") == []
    assert kinds(img() + b"Midjourney trainedAlgorithmicMedia") == []      # after the picture data: not metadata
    assert kinds(png(Software="Android Screenshot")) == []
    assert kinds(img()[:9]) == kinds(img("PNG")[:30]) == []                  # cut-off files


def stand_in(path, inputs, nodes, inits=()):
    onnx = pytest.importorskip("onnx")
    h, T = onnx.helper, onnx.TensorProto
    g = h.make_graph(nodes(h), "g", [h.make_tensor_value_info("x", T.FLOAT, inputs)], [h.make_tensor_value_info("y", T.FLOAT, None)],
                     [onnx.numpy_helper.from_array(np.asarray(v), k) for k, v in inits])
    m = h.make_model(g, opset_imports=[h.make_opsetid("", 13)])
    m.ir_version = 8
    path.parent.mkdir(parents=True, exist_ok=True)
    onnx.save(m, str(path))


def test_edit_model(tmp_path, monkeypatch):
    monkeypatch.setattr(learned, "ROOT", tmp_path)
    assert learned.available() == []
    # stand-in: "edited" where the red channel is bright
    stand_in(tmp_path / "models/upi/upi_tamper.onnx", [1, 4, "h", "w"], lambda h: [h.make_node("Slice", ["x", "a", "b", "ax"], ["r"]), h.make_node("Sub", ["r", "one"], ["d"]), h.make_node("Mul", ["d", "ten"], ["y"])],
             [("a", np.array([0])), ("b", np.array([1])), ("ax", np.array([1])), ("one", np.float32(1)), ("ten", np.float32(10))])
    (tmp_path / "models/upi/upi_tamper.json").write_text(json.dumps({"threshold": .5}))
    (tmp_path / "models/upi/val_results.md").write_text("| recall | 0.859 (322/375) |\n| false-alarm rate | 0.051 (19/375) |")
    assert learned.available() == ["upi"]
    assert "322 of 375" in learned.measured("upi") and "19 of 375" in learned.measured("upi")
    a = np.zeros((2100, 333, 3), np.uint8)
    r = learned.check("upi", a)
    assert not r["flagged"] and r["boxes"] == []
    a[1500:1540, 100:180] = (0, 0, 255)
    r = learned.check("upi", a)
    x, y, w, h = r["boxes"][0]
    assert r["flagged"] and len(r["boxes"]) == 1 and abs(x - 100) < 8 and abs(y - 1500) < 8 and abs(w - 80) < 16 and r["overlay"].shape == a.shape


def test_same_preprocessing_as_training():
    import sys
    sys.path.insert(0, str(learned.ROOT / "upi_model"))
    predict_upi = pytest.importorskip("predict_upi")
    a = np.random.default_rng(0).integers(0, 255, (50, 70, 3), np.uint8)
    assert np.array_equal(learned._to_input(a), predict_upi.to_input(a))


def wav(seconds, amp=.3):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setparams((1, 2, 8000, 0, "NONE", ""))
        w.writeframes((np.sin(np.arange(int(8000 * seconds)) * .2) * amp * 32767).astype("<i2").tobytes())
    return b.getvalue()


def test_voice(tmp_path, monkeypatch):
    pytest.importorskip("av")
    monkeypatch.setattr(voice, "DIR", tmp_path)
    assert not voice.available()
    stand_in(tmp_path / "voice.onnx", [1, 32000], lambda h: [h.make_node("ReduceMax", ["x"], ["m"], axes=[1], keepdims=1), h.make_node("Neg", ["m"], ["n"]), h.make_node("Concat", ["n", "m"], ["y"], axis=1)])
    (tmp_path / "voice.json").write_text('{"normalize": true}')
    assert voice.available()
    r = voice.check(wav(5))
    assert [t for t, _ in r["parts"]][:4] == [0, 1, 2, 3] and r["score"] > .9 and abs(r["seconds"] - 5) < .1
    assert len(voice.check(wav(.5))["parts"]) == 1
    assert voice.check(wav(3, 0))["score"] is None
    with pytest.raises(voice.VoiceError):
        voice.check(b"not audio")


def test_spectra_is_preferred_and_scored_the_right_way_round(tmp_path, monkeypatch):
    pytest.importorskip("av")
    monkeypatch.setattr(voice, "DIR", tmp_path)
    for name, value in (("genuine", 6.0), ("ai", -6.0)):      # stand-in: a constant "genuine" output
        voice._net.cache_clear()
        stand_in(tmp_path / "spectra-0.onnx", [1, 64600], lambda h: [h.make_node("ReduceMean", ["x"], ["m"], axes=[1], keepdims=1), h.make_node("Mul", ["m", "zero"], ["z"]), h.make_node("Add", ["z", "c"], ["y"])],
                 [("zero", np.float32(0)), ("c", np.array([[0, value]], np.float32))])
        r = voice.check(wav(9))
        assert r["kind"] == "spectra" and (r["score"] > .9) == (name == "ai")
        assert r["parts"][0][0] == 0 and r["parts"][-1][0] == pytest.approx(9 - 64600 / 16000, abs=.1)      # the end is covered
        assert len(voice.check(wav(1.5))["parts"]) == 1


def test_short_clip_is_repeated_for_spectra():
    x = np.arange(1, 10001, dtype=np.float32)
    v = voice.windows(x, "spectra")[0][1]
    assert len(v) == 64600 and np.array_equal(v[10000:20000], x)


def test_saved_cutoff_is_used(tmp_path, monkeypatch):
    monkeypatch.setattr(voice, "DIR", tmp_path)
    assert voice.threshold() == voice.SPECTRA_THR
    (tmp_path / "spectra.json").write_text('{"threshold": -3.5}')
    assert voice.threshold() == -3.5


def test_calibration_uses_one_half_and_reports_the_other():
    import sys
    sys.path.insert(0, str(learned.ROOT / "voice_model"))
    import calibrate
    rng = np.random.default_rng(0)
    rows = [dict(lang=l, ai=a, rank=r, quality=q, z=float(rng.normal(-8 if a else -2, .8))) for l in "xy" for a in (0, 1) for r in range(20) for q in ("clean", "WhatsApp")]
    thr = calibrate.choose([r for r in rows if r["rank"] % 2 == 0])
    held = [r for r in rows if r["rank"] % 2]
    assert -7 < thr < -3 and calibrate.rates(held, thr)[0] > .95 and calibrate.rates(held, thr)[1] < .05


def speech(seconds, noise=0.0):
    """Loud and quiet half-seconds, like talking with pauses."""
    n = int(8000 * seconds)
    t = np.arange(n)
    x = np.sin(t * .2) * .3 * ((t // 4000) % 2 == 0) + np.random.default_rng(0).normal(0, noise + 1e-4, n)
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setparams((1, 2, 8000, 0, "NONE", ""))
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return b.getvalue()


def test_noise_is_reported_instead_of_a_clean_result(tmp_path, monkeypatch):
    pytest.importorskip("av")
    monkeypatch.setattr(voice, "DIR", tmp_path)
    for value, noise, level in ((3.0, 0, "none"), (3.0, .1, "noisy"), (-5.0, .1, "ai")):
        voice._net.cache_clear()
        stand_in(tmp_path / "spectra-0.onnx", [1, 64600], lambda h: [h.make_node("ReduceMean", ["x"], ["m"], axes=[1], keepdims=1), h.make_node("Mul", ["m", "zero"], ["z"]), h.make_node("Add", ["z", "c"], ["y"])],
                 [("zero", np.float32(0)), ("c", np.array([[0, value]], np.float32))])
        assert voice.check(speech(5, noise), hindi_english=True)["level"] == level


def test_grey_zone_is_unclear_not_clean(tmp_path, monkeypatch):
    pytest.importorskip("av")
    monkeypatch.setattr(voice, "DIR", tmp_path)
    (tmp_path / "spectra.json").parent.mkdir(exist_ok=True)
    (tmp_path / "spectra.json").write_text('{"threshold": -3.7}')
    for value, level in ((-5.0, "ai"), (-3.6, "unclear"), (-1.2, "unclear"), (0.5, "unclear"), (2.0, "none")):
        voice._net.cache_clear()
        stand_in(tmp_path / "spectra-0.onnx", [1, 64600], lambda h: [h.make_node("ReduceMean", ["x"], ["m"], axes=[1], keepdims=1), h.make_node("Mul", ["m", "zero"], ["z"]), h.make_node("Add", ["z", "c"], ["y"])],
                 [("zero", np.float32(0)), ("c", np.array([[0, value]], np.float32))])
        assert voice.check(speech(5))["level"] == level


def test_hindi_uses_the_original_cutoff(tmp_path, monkeypatch):
    pytest.importorskip("av")
    monkeypatch.setattr(voice, "DIR", tmp_path)
    (tmp_path / "spectra.json").write_text('{"threshold": -3.7}')
    voice._net.cache_clear()
    stand_in(tmp_path / "spectra-0.onnx", [1, 64600], lambda h: [h.make_node("ReduceMean", ["x"], ["m"], axes=[1], keepdims=1), h.make_node("Mul", ["m", "zero"], ["z"]), h.make_node("Add", ["z", "c"], ["y"])],
             [("zero", np.float32(0)), ("c", np.array([[0, -3.0]], np.float32))])
    assert voice.check(wav(5), hindi_english=True)["level"] == "ai" and voice.check(wav(5), hindi_english=True)["score"] > .8
    assert voice.check(speech(5))["level"] == "unclear"


def test_speaker_features_and_levels(tmp_path, monkeypatch):
    pytest.importorskip("av")
    from core import speaker
    monkeypatch.setattr(voice, "DIR", tmp_path)
    assert not speaker.available()
    f = speaker.fbank(voice.load(speech(3)))
    assert f.shape[1] == 80 and abs(f.mean()) < 1e-3 and np.isfinite(f).all()
    # stand-in: the average of the features' absolute value per band
    stand_in(tmp_path / "speaker.onnx", [1, "t", 80], lambda h: [h.make_node("Abs", ["x"], ["a"]), h.make_node("ReduceMean", ["a"], ["y"], axes=[1], keepdims=0)])
    speaker._net.cache_clear()

    class Net:      # the real model calls its input "feats"
        def __init__(self, s): self.s = s
        def run(self, _, d): return self.s.run(None, {"x": d["feats"]})
    real = speaker._net
    monkeypatch.setattr(speaker, "_net", lambda p, m: Net(real(p, m)))
    a = speech(6)
    r = speaker.compare(a, a)
    assert r["level"] == "same" and r["similarity"] == pytest.approx(1, abs=1e-5)
    with pytest.raises(voice.VoiceError, match="genuine"):
        speaker.compare(a, speech(1))


def test_every_combination_has_a_careful_conclusion():
    from core import speaker
    for ai in ("ai", "unclear", "noisy", "none"):
        for same in ("same", "unclear", "different"):
            tone, label, why = speaker.conclude(ai, same)
            assert label and why and ("clone" in label.lower() and "Possible" in label) == (ai == "ai" and same != "different")


def test_voice_screen_and_report():
    pytest.importorskip("av")
    import sys
    sys.path.insert(0, str(learned.ROOT / "app"))
    import voice_view as V
    from core.voice_report import voice_report_pdf
    x = voice.load(speech(6))
    r = dict(parts=[(0.0, .9), (2.0, .1)], window=4.0, score=.7, clarity=30.0)
    t = V.track(x, r)
    assert len(t["h"]) == len(t["q"]) == V.BARS and t["q"][0] == .9 and t["q"][75] == .5 and t["q"][-1] == .1
    for tone in ("ok", "warn", "bad"):
        html, h = V.panel(tone, "T", "w", [("Suspicious", "<script>alert(1)</script>.mp3", t)] * 2, .7, .4)
        assert "<script>alert" not in html and h > 400 and V.STEPS[tone]
    pdf = voice_report_pdf("#1 x", "o", "Hindi", "Possible voice clone", "w", [dict(role="Suspicious", name="a.mp3", sha="0" * 64, track=t)], r, .44)
    assert pdf[:4] == b"%PDF"
