"""The result screen of the Deepfake check page: verdict, picture with the checked faces, and meters. Plain HTML, works offline."""
from __future__ import annotations

import base64
from html import escape

import cv2

from core import deepfake
from voice_view import CSS, ICONS, meter

COL = {"bad": "#FF6B6B", "warn": "#F2B84B", "ok": "#4CC2B4"}
FACE_METERS = (("swap, photo model", "photo", "photo"), ("swap, video model", "face", "score"))
IMAGE_STEPS = {
    "bad": ["Look for mistakes by eye: hands, text, reflections, shadows and repeated objects.", "Ask the sender for the original file and for other photos taken at the same time.", "Compare it with the place, vehicle or object itself.", "Send the original to the forensic lab with this result."],
    "warn": ["Ask for the original file, not a forwarded copy.", "Ask for other photos taken at the same time.", "Compare it with the place, vehicle or object itself."],
    "ok": ["A real photo can still be old or from another place. Search for it online.", "Check the date and camera details in Review.", "Compare it with the place, vehicle or object itself."],
}
STEPS = {
    "bad": ["Get the original file from the phone it was received on, not a forwarded copy.", "Search for the picture online: the real person's photo may be public.",
            "Ask the platform for the account's registration and login details.", "Send the original to the forensic lab with this result."],
    "warn": ["Ask for the original file. WhatsApp and screenshots remove detail.", "Compare the face with another genuine photo of the person.", "Send it to the forensic lab if the case depends on it."],
    "ok": ["If the picture came through WhatsApp, ask for the original file and check that.", "A genuine photo can still be stolen. Search for it online.", "Check that the account and phone number fit the person."],
}
EXTRA = """.g{display:grid;grid-template-columns:minmax(0,1.05fr) minmax(0,1fr);gap:30px;margin-top:24px}.im{position:relative;display:inline-block;line-height:0;border-radius:2px;overflow:hidden}
.im img{max-width:100%;max-height:440px}.fb{position:absolute;border:2px solid}.fb b{position:absolute;left:-2px;top:-2px;font-size:13px;line-height:1;color:#08152A;padding:4px 7px}
.f{display:flex;gap:16px;align-items:center;padding:14px 0;border-bottom:1px solid rgba(255,255,255,.12)}.f:first-child{padding-top:0}.f img{width:76px;height:76px;border-radius:2px;flex:none}.f>div{flex:1;min-width:0}
.n{color:#B9C6D8;font-size:13.5px;line-height:1.45;padding-top:14px}@media(max-width:640px){.g{grid-template-columns:1fr}}"""


def _jpg(bgr, side=900) -> str:
    k = min(1.0, side / max(bgr.shape[:2]))
    if k < 1:
        bgr = cv2.resize(bgr, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    return "data:image/jpeg;base64," + base64.b64encode(cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 88])[1]).decode()


def _meter(title, kind, score, low, high):
    sure, unsure = deepfake.limits(kind)
    return meter(title, score, f"{score * 100:.0f} / 100", [(unsure, COL["ok"]), (sure, COL["warn"]), (1, COL["bad"])], low, high)


def panel(bgr, r: dict, verdict=None) -> tuple[str, int]:
    """(HTML, height). verdict: for a check of the whole picture, which says nothing about faces."""
    tone, title, why = verdict or deepfake.conclude(r)
    H, W = bgr.shape[:2]
    faces = r["faces"] or []
    boxes = "".join(f'<div class="fb" style="left:{f["box"][0] / W * 100:.2f}%;top:{f["box"][1] / H * 100:.2f}%;width:{f["box"][2] / W * 100:.2f}%;height:{f["box"][3] / H * 100:.2f}%;border-color:{COL[f["level"]]}">'
                    f'<b style="background:{COL[f["level"]]}">{i}</b></div>' for i, f in enumerate(faces, 1))
    rows = "".join(f'<div class="f"><img src="{_jpg(f["crop"], 160)}" alt=""><div>{"<div style=height:14px></div>".join(_meter(f"Face {i}: {n}", k, f[v], "Looks genuine", "Looks altered") for n, k, v in FACE_METERS if f.get(v) is not None)}</div></div>' for i, f in enumerate(faces, 1))
    for kind, name in (("newer", "Whole picture: newer AI tools"), ("picture", "Whole picture: older AI tools")):
        if r.get(kind) is not None:
            rows += f'<div class="f"><div>{_meter(name, kind, r[kind], "Looks like a photo", "Looks AI-made")}</div></div>'
    notes = []
    if verdict:
        pass
    elif r["faces"] is None:
        notes.append("The face model is not installed, so faces were not checked.")
    elif not faces:
        notes.append("No face large enough to check was found." if r["small"] else "No face was found.")
    elif r["small"]:
        notes.append(f"{r['small']} smaller face(s) could not be checked.")
    if r["picture"] is None and r.get("newer") is None:
        notes.append("The AI picture model is not installed, so the picture as a whole was not checked.")
    html = (f'<!DOCTYPE html><html><head><meta charset="utf-8"><style>{CSS}{EXTRA}</style></head><body><div class="p {tone}"><div class="v"><div class="ic"><svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.2" '
            f'stroke-linecap="round" stroke-linejoin="round">{ICONS[tone]}</svg></div><div><h1>{escape(title)}</h1><p>{escape(why)}</p></div></div>'
            f'<div class="g"><div><div class="im"><img src="{_jpg(bgr)}" alt="">{boxes}</div></div><div>{rows}{"".join(f"<div class=n>{escape(n)}</div>" for n in notes)}</div></div></div></body></html>')
    return html, 145 + int(max(min(440, 530 * H / W), (180 if any(f.get("photo") is not None and f.get("score") is not None for f in faces) else 106) * len(faces) + 92 * 2 + 40 * len(notes)))
