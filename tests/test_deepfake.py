"""Deepfake check: the steps around the models, with small stand-in models."""
import sys
from pathlib import Path

import numpy as np
import pytest

from core import deepfake as D

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))


def result(faces=(), picture=0.1, small=0, newer=0.1):
    crop = np.zeros((256, 256, 3), np.uint8)
    return dict(faces=[dict(box=(10, 10, 90, 90), crop=crop, score=s, photo=.02, level=D.level("face", s)) for s in faces], small=small, picture=picture, picture_level=D.level("picture", picture), newer=newer, newer_level=D.level("newer", newer))


@pytest.mark.parametrize("r,tone,title", [
    (result([.97]), "bad", "Possible face swap"), (result([.1, .96, .99]), "bad", "Possible face swap"), (result([.1], .97), "bad", "Possible AI-made picture"),
    (result([.97], .97), "bad", "Possible AI-made picture"), (result([.1], newer=.85), "bad", "Possible AI-made picture"), (result([.1], newer=.7), "warn", "Undecided"), (result([.92]), "warn", "Undecided"), (result([], .1, 2), "warn", "Face too small to check"), (result([.1]), "ok", "No sign of a deepfake")])
def test_conclusions(r, tone, title):
    assert D.conclude(r)[:2] == (tone, title)


def test_aligned_face_has_its_points_where_the_model_expects_them():
    want = (D.POINTS + .15) / 1.3 * 256
    pts = D.POINTS * 300 + [140, 90]
    im = np.zeros((600, 700, 3), np.uint8)
    for x, y in pts:
        im[int(y) - 6:int(y) + 7, int(x) - 6:int(x) + 7] = 255
    crop = D.align(im, pts, 256)
    assert D.align(im, pts).shape[0] == pytest.approx(390, abs=1)
    assert crop.shape == (256, 256, 3) and all(crop[int(y), int(x)].min() > 200 for x, y in want)


def test_prepare_takes_the_middle():
    im = np.zeros((300, 900, 3), np.uint8)
    im[:, 350:550] = 255
    x = D._prepare(im, 224, 224, D.INET, 2)
    assert x.shape == (3, 224, 224) and x[0, 112, 112] > 2 and x[0, 112, 5] < -1.5


def test_missing_models_are_reported(monkeypatch, tmp_path):
    monkeypatch.setattr(D, "DIR", tmp_path)
    assert D.available() == dict(face=False, picture=False, newer=False, photo=False)
    r = D.check(np.zeros((50, 50, 3), np.uint8))
    assert r["faces"] is None and r["picture"] is None and r["newer"] is None


def test_panel_shows_every_face():
    import deepfake_view as V
    r = result([.97, .2], .3)
    html, h = V.panel(np.zeros((400, 300, 3), np.uint8), r)
    assert html.count('class="fb"') == 2 and "Possible face swap" in html and h > 400 and all(V.STEPS[t] for t in ("bad", "warn", "ok"))


def test_wide_crop_is_square_and_stays_inside():
    im = np.zeros((300, 200, 3), np.uint8)
    assert D.wide_crop(im, (80, 100, 40, 60)).shape == (114, 114, 3)
    assert D.wide_crop(im, (0, 0, 150, 190)).shape == (200, 200, 3)


def test_ai_image_verdicts():
    r = lambda p, n: dict(faces=[], small=0, picture=p, newer=n, picture_level=D.level("picture", p), newer_level=D.level("newer", n))      # noqa: E731
    assert D.conclude_image(r(.1, .95))[0] == "bad" and D.conclude_image(r(.95, .1))[0] == "bad"
    assert D.conclude_image(r(.1, .7))[0] == "warn" and D.conclude_image(r(.1, .1))[0] == "ok"
    assert D.conclude_image(r(.1, .1), [("made", "Midjourney")])[1] == "Labelled as AI" and D.conclude_image(r(.1, .1), [("credentials", "x")])[0] == "ok"
