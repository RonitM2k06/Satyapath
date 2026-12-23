"""One-page PDF of a voice check, to go with the recording to the forensic lab."""
from __future__ import annotations

from datetime import datetime

from reportlab.graphics.shapes import Drawing, Rect
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, Spacer

from core import report as R, speaker, voice

LIMITS = ["This is a first check for the officer, not a forensic opinion. It must not be the only basis for a decision about a person.",
          "Very good clones, the newest cloning tools, strong noise and a clone played through a loudspeaker can be missed. A genuine voice can be flagged by mistake.",
          "It was tested mainly on Hindi. It wrongly flags many genuine voices in Tamil, Assamese and Nepali.",
          "The detectors are public models: Spectra-0 by lab260 (AI voices) and WeSpeaker ResNet34-LM (same person)."]


def _wave(t: dict) -> Drawing:
    w, h = R.W, 16 * mm
    d, s = Drawing(w, h), w / len(t["h"])
    for i, (v, q) in enumerate(zip(t["h"], t["q"])):
        d.add(Rect(i * s, (h - v * h) / 2, s * .65, v * h, fillColor=colors.HexColor("#C62828" if q >= .5 else "#D98A12" if q >= voice.SURE else "#1D7F75"), strokeColor=None))
    return d


def voice_report_pdf(case_title: str, officer: str, language: str, title: str, why: str, files: list[dict], ai: dict, similarity=None, caller=None, close=speaker.CLOSE) -> bytes:
    """files: [{'role', 'name', 'sha', 'track'}]"""
    P, S = R.P, R.SMALL
    story = [Paragraph("Voice check", R.H1), P(R.DISCLAIMER), P(f"Case: {case_title} | Prepared by: {officer or '-'} | {datetime.now():%d %b %Y, %H:%M}"), Spacer(1, 8),
             Paragraph(f"Result: {R._t(title)}", R.H2), P(why), Spacer(1, 4)]
    for f in files:
        story += [Paragraph(R._t(f"{f['role']}: {f['name']}"), R.H2), _wave(f["track"]), P(f"Length {f['track']['s']:.1f} s | SHA-256 {f['sha']}", S)]
    story += [P("Red: sounds AI-made. Amber: unclear. Green: sounds human.", S), Paragraph("Measurements", R.H2)]
    rows = [["Check", "Value", "How to read it"], [P("Signs of AI", S), P(f"{ai['score']:.2f}", S), P("0 = sounds human, 1 = sounds AI-made, 0.50 = cut-off", S)]]
    if similarity is not None:
        rows.append([P("Voice similarity", S), P(f"{similarity:.2f}", S), P(f"Close match from {close:.2f}, different below {speaker.DIFFERENT:.2f}", S)])
    if caller is not None:
        rows.append([P("Similarity to the suspected caller", S), P(f"{caller:.2f}", S), P(f"One voice must be closer by {speaker.CLOSER:.2f} to be named", S)])
    rows += [[P("Recording clarity", S), P(f"{ai['clarity']:.0f} dB", S), P(f"Below {voice.NOISY_DB:.0f} dB is too noisy to rule out an AI voice", S)], [P("Language chosen", S), P(language, S), P("Sets the cut-off that is used", S)]]
    story += [R._table(rows, [38 * mm, 40 * mm, R.W - 78 * mm]), Paragraph("Limitations", R.H2)] + [P("- " + t) for t in LIMITS]
    return R._build(story, "Satyapath voice check")
