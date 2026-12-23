"""A colour filter on a real photo must not be called AI."""
import numpy as np

from core import deepfake as D

IM = np.random.default_rng(0).integers(0, 255, (64, 64, 3), np.uint8)


def scores(*v):
    it = iter(v)
    return lambda im, *more: next(it)


def test_a_flag_that_disappears_without_the_tint_is_not_sure():
    v = D.steady("newer", scores(.97, .70, .72, .30), IM)
    assert D.level("newer", v) == "warn"                                             # some versions still look odd: undecided
    assert D.level("newer", D.steady("newer", scores(.97, .1, .2, .3), IM)) == "ok"
    assert D.level("photo", D.steady("photo", scores(.98, .9, .9, .9, .05), IM)) == "ok"


def test_a_steady_flag_stays_and_a_clean_picture_is_scored_once():
    assert D.level("newer", D.steady("newer", scores(.97, .95, .93, .9), IM)) == "bad"
    assert D.level("photo", D.steady("photo", scores(.98, .97, .97, .98, .97), IM)) == "bad"
    assert D.steady("newer", scores(.2), IM) == .2


def test_undecided_mentions_filters():
    r = dict(faces=[], small=0, picture=.1, picture_level="ok", newer=.7, newer_level="warn")
    assert "filter" in D.conclude(r)[2] and "filter" in D.conclude_image(r)[2]
