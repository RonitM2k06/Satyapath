"""Generate the synthetic labelled evidence dataset (ROADMAP Phase 1).

Everything is drawn with PIL / OpenCV / reportlab: no real documents, logos or people.
Output: data/synthetic/*.jpg|pdf, refs/emblem_*.png + refs/refs.json, data/labels.csv.
Deterministic for a fixed --seed (same inputs -> byte-identical raster files).

Usage:  python scripts/make_synthetic.py [--seed 42]
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import random
import sys
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import numpy as np
import pymupdf  # noqa: F401  (used only for the sanity check at the end)
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from PIL.TiffImagePlugin import IFDRational
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject, StreamObject
from reportlab.pdfgen import canvas as rl_canvas

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "synthetic"
REFS = ROOT / "refs"
LABELS = ROOT / "data" / "labels.csv"

# --------------------------------------------------------------------------- fonts
_FONT_DIRS = [Path("C:/Windows/Fonts"), Path("/usr/share/fonts/truetype/msttcorefonts"), Path("/Library/Fonts")]
_FONT_FILES = {
    "reg": ("arial.ttf", 0), "bold": ("arialbd.ttf", 0),
    "alt": ("calibri.ttf", 0), "altb": ("calibrib.ttf", 0),
    "hi": ("Nirmala.ttc", 0), "hib": ("Nirmala.ttc", 1),
}
_font_cache: dict = {}


def F(key: str, size: int) -> ImageFont.FreeTypeFont:
    if (key, size) not in _font_cache:
        name, idx = _FONT_FILES[key]
        for d in _FONT_DIRS:
            if (d / name).exists():
                _font_cache[(key, size)] = ImageFont.truetype(str(d / name), size, index=idx)
                break
        else:
            sys.exit(f"Font {name} not found; edit _FONT_DIRS in make_synthetic.py")
    return _font_cache[(key, size)]


# --------------------------------------------------------------------------- helpers
def jpeg_rt(img: Image.Image, q: int) -> Image.Image:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=q)
    buf.seek(0)
    return Image.open(buf).convert("RGB")


PHONES = [("samsung", "SM-S911B"), ("Xiaomi", "2201123G"), ("Apple", "iPhone 14"), ("OnePlus", "CPH2449"),
          ("Google", "Pixel 7"), ("vivo", "V2250")]
BENIGN_SW = ["Android", "MIUI Screenshot", "Snipping Tool"]
EDITORS = ["Adobe Photoshop 25.0", "Canva", "PicsArt", "Snapseed 2.19", "Adobe Photoshop 24.5", "GIMP 2.10.34"]
EXIF_FMT = "%Y:%m:%d %H:%M:%S"


def rand_dt(rng, start=datetime(2026, 1, 3, 7, 0), days=320):
    return start + timedelta(days=rng.randint(0, days), minutes=rng.randint(0, 900), seconds=rng.randint(0, 59))


def build_exif(spec: dict) -> Image.Exif:
    """spec keys: make, model, software, dt_orig, dt_mod (EXIF date strings)."""
    ex = Image.Exif()
    if "make" in spec:
        ex[0x010F], ex[0x0110] = spec["make"], spec["model"]
    if "software" in spec:
        ex[0x0131] = spec["software"]
    if "dt_mod" in spec:
        ex[0x0132] = spec["dt_mod"]
    if "dt_orig" in spec or "exposure" in spec:
        sub = ex.get_ifd(0x8769)
        if "dt_orig" in spec:
            sub[0x9003] = sub[0x9004] = spec["dt_orig"]
        if "exposure" in spec:  # what a phone camera writes alongside Make/Model
            sub[0x829A] = IFDRational(*spec["exposure"])
            sub[0x829D] = IFDRational(*spec["fnumber"])
            sub[0x8827] = spec["iso"]
            sub[0x920A] = IFDRational(*spec["focal"])
    return ex


def describe_exif(spec: dict | None) -> str:
    if not spec:
        return "none"
    parts = []
    if "make" in spec:
        parts.append(f"camera={spec['make']} {spec['model']}" + (" +exposure" if "exposure" in spec else ""))
    if "software" in spec:
        parts.append(f"software={spec['software']}")
    if "dt_orig" in spec and "dt_mod" in spec:
        parts.append("dates=consistent" if spec["dt_orig"] == spec["dt_mod"] else "dates=MISMATCH(orig<modified)")
    return " ".join(parts)


def save_jpeg(img: Image.Image, path: Path, q: int, exif: dict | None = None) -> None:
    kw = {"exif": build_exif(exif)} if exif else {}
    img.convert("RGB").save(path, "JPEG", quality=q, **kw)


def indian(n: int) -> str:
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts + [tail])


_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else " " + _ONES[n % 10])
    if n < 1000:
        return _ONES[n // 100] + " hundred" + ("" if n % 100 == 0 else " " + words(n % 100))
    if n < 100000:
        return words(n // 1000) + " thousand" + ("" if n % 1000 == 0 else " " + words(n % 1000))
    return words(n // 100000) + " lakh" + ("" if n % 100000 == 0 else " " + words(n % 100000))


def alter_digits(s: str, rng: random.Random) -> str:
    """Change one digit, keeping the string the same length/width."""
    idx = [i for i, c in enumerate(s) if c.isdigit()]
    i = rng.choice(idx[1:] if len(idx) > 1 else idx)
    new = rng.choice([d for d in "123456789" if d != s[i]])
    return s[:i] + new + s[i + 1:]


NAMES = ["Ravi Kumar", "Anita Sharma", "Mohammed Irfan", "Priya Nair", "Sandeep Verma", "Kavita Joshi",
         "Arjun Reddy", "Neha Gupta", "Suresh Patil", "Meena Iyer", "Vikram Singh", "Pooja Desai",
         "Rahul Mehta", "Sunita Das", "Imran Sheikh", "Deepa Menon"]
HINDI_NAMES = ["रवि कुमार", "अनीता शर्मा", "सुरेश पाटिल", "प्रिया नायर", "विक्रम सिंह", "मीना अय्यर"]
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def rand_date(rng):
    return f"{rng.randint(1, 28):02d} {rng.choice(MONTHS)} 2026, {rng.randint(1, 12):02d}:{rng.randint(0, 59):02d} {rng.choice(['AM', 'PM'])}"


def upi_id(name, rng):
    return name.lower().replace(" ", ".") + str(rng.randint(10, 99)) + "@demoupi"


def utr(rng):
    return "".join(rng.choice("0123456789") for _ in range(12))


def union_box(b1, b2, pad, size):
    x0, y0 = max(min(b1[0], b2[0]) - pad, 0), max(min(b1[1], b2[1]) - pad, 0)
    x1, y1 = min(max(b1[2], b2[2]) + pad, size[0]), min(max(b1[3], b2[3]) + pad, size[1])
    return x0, y0, x1, y1


def render_text_layer(size, xy, anchor, text, font, fill, bg, render):
    """Draw text on a bg-coloured layer. 'plain' = same engine as the base; 'ss' = 3x supersampled (no hinting,
    softer); 'aliased' = 1-bit rendering then a light blur. The base text always uses 'plain'."""
    w, h = size
    if render == "ss":
        k = 3
        big = Image.new("RGB", (w * k, h * k), bg)
        ImageDraw.Draw(big).text((xy[0] * k, xy[1] * k), text, font=font.font_variant(size=font.size * k), fill=fill, anchor=anchor)
        return big.resize((w, h), Image.LANCZOS)
    layer = Image.new("RGB", size, bg)
    dr = ImageDraw.Draw(layer)
    if render == "aliased":
        dr.fontmode = "1"
    dr.text(xy, text, font=font, fill=fill, anchor=anchor)
    return layer.filter(ImageFilter.GaussianBlur(0.4)) if render == "aliased" else layer


def patch_text(img, xy, anchor, old, new, f_old, f_new, bg, fill, q, blur, pad=5, render="plain", scale=1.0, align=False):
    """Replace text with a patch that has its own JPEG history (quality q). The patch is cropped from the image
    itself so its surroundings stay identical; the new text is drawn on a separate layer (different rendering,
    optionally rescaled before pasting). With align=True the patch box is snapped to the 8x8 JPEG grid."""
    d = ImageDraw.Draw(img)
    b1 = d.textbbox(xy, old, font=f_old, anchor=anchor)
    b2 = d.textbbox(xy, new, font=f_new, anchor=anchor)
    grow = int(0.12 * max(b2[2] - b2[0], b2[3] - b2[1])) if scale != 1.0 else 0
    x0, y0, x1, y1 = union_box(b1, b2, pad + grow, img.size)
    if align:
        x0, y0 = x0 & ~7, y0 & ~7
        x1, y1 = min((x1 + 7) & ~7, img.size[0]), min((y1 + 7) & ~7, img.size[1])
    patch = img.crop((x0, y0, x1, y1))
    ImageDraw.Draw(patch).rectangle([b1[0] - x0 - 2, b1[1] - y0 - 2, b1[2] - x0 + 2, b1[3] - y0 + 2], fill=bg)
    lx0, ly0, lw, lh = b2[0] - 3, b2[1] - 3, b2[2] - b2[0] + 6, b2[3] - b2[1] + 6
    layer = render_text_layer((lw, lh), (xy[0] - lx0, xy[1] - ly0), anchor, new, f_new, fill, bg, render)
    if blur:
        layer = layer.filter(ImageFilter.GaussianBlur(blur))
    if scale != 1.0:
        layer = layer.resize((max(1, round(lw * scale)), max(1, round(lh * scale))), Image.BICUBIC)
    cx, cy = lx0 - x0 + lw / 2, ly0 - y0 + lh / 2
    patch.paste(layer, (round(cx - layer.width / 2), round(cy - layer.height / 2)))
    img.paste(jpeg_rt(patch, q), (x0, y0))
    return (x0, y0, x1 - x0, y1 - y0)


def fmt_boxes(boxes):
    return "|".join(" ".join(str(int(v)) for v in b) for b in boxes)


# --------------------------------------------------------------------------- emblems
ISSUERS = [
    ("Aravalli State Police", "Home Department"),
    ("Kavera Gramin Bank", "Rural Banking Division"),
    ("Himgiri Revenue Department", "Land Records Office"),
    ("Sindhu Municipal Council", "Civic Administration"),
    ("Cyber Suraksha Cell", "Directorate of Digital Safety"),
    ("Malwa Urban Co-op Bank", "Head Office"),
    ("Konkan Transport Office", "Regional Transport Authority"),
    ("Vindhya Payments Ltd", "Merchant Services"),
]
HINDI_ISSUERS = ["अरावली राज्य पुलिस", "कावेरा ग्रामीण बैंक", "हिमगिरि राजस्व विभाग", "सिंधु नगर परिषद",
                 "साइबर सुरक्षा प्रकोष्ठ", "मालवा शहरी सहकारी बैंक", "कोंकण परिवहन कार्यालय", "विंध्य पेमेंट्स लिमिटेड"]
PALETTES = [((20, 50, 120), (200, 160, 40)), ((10, 110, 70), (230, 230, 230)), ((140, 30, 30), (240, 200, 90)),
            ((60, 60, 70), (60, 160, 200)), ((90, 30, 130), (240, 190, 60)), ((0, 90, 130), (240, 120, 40)),
            ((120, 70, 20), (235, 220, 170)), ((20, 20, 20), (210, 40, 60))]
INITIALS = ["AP", "KG", "HR", "SM", "CS", "MU", "KT", "VP"]
EMB_BOX = (317, 40, 160, 160)  # emblem position on the notice template (x, y, w, h)
NOTICE_SIZE = (794, 1123)


def _pts(cx, cy, r, n, rot=0.0):
    return [(cx + r * math.cos(rot + 2 * math.pi * i / n), cy + r * math.sin(rot + 2 * math.pi * i / n)) for i in range(n)]


def draw_emblem(idx: int, size: int = 256) -> Image.Image:
    S = 512
    c1, c2 = PALETTES[idx]
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx = cy = S // 2
    d.ellipse([8, 8, S - 8, S - 8], fill=(250, 250, 245, 255), outline=c1, width=26)
    d.ellipse([52, 52, S - 52, S - 52], outline=c2, width=6)
    r = 170
    if idx == 0:    # 8-point star
        pts = []
        for i in range(16):
            pts.append((cx + (r if i % 2 == 0 else r * 0.5) * math.cos(i * math.pi / 8 - math.pi / 2),
                        cy + (r if i % 2 == 0 else r * 0.5) * math.sin(i * math.pi / 8 - math.pi / 2)))
        d.polygon(pts, fill=c1)
    elif idx == 1:  # wheel
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=c1, width=14)
        for p in _pts(cx, cy, r, 12):
            d.line([(cx, cy), p], fill=c1, width=8)
    elif idx == 2:  # shield
        d.polygon([(cx - r, cy - r * .8), (cx + r, cy - r * .8), (cx + r, cy + r * .1), (cx, cy + r), (cx - r, cy + r * .1)], fill=c1)
        d.rectangle([cx - 14, cy - r * .8, cx + 14, cy + r * .9], fill=c2)
    elif idx == 3:  # sun with rays
        for i in range(16):
            a = i * math.pi / 8
            d.polygon([(cx + 100 * math.cos(a - .12), cy + 100 * math.sin(a - .12)), (cx + r * math.cos(a), cy + r * math.sin(a)),
                       (cx + 100 * math.cos(a + .12), cy + 100 * math.sin(a + .12))], fill=c1)
    elif idx == 4:  # lotus petals
        for i in range(8):
            a = i * math.pi / 4
            px, py = cx + 95 * math.cos(a), cy + 95 * math.sin(a)
            d.ellipse([px - 55, py - 55, px + 55, py + 55], fill=c1, outline=c2, width=5)
    elif idx == 5:  # nested arcs
        for k, rr in enumerate((r, r - 45, r - 90)):
            d.pieslice([cx - rr, cy - rr, cx + rr, cy + rr], 180, 360, fill=c1 if k % 2 == 0 else c2)
        d.rectangle([cx - r, cy, cx + r, cy + 40], fill=c1)
    elif idx == 6:  # hexagon + triangle
        d.polygon(_pts(cx, cy, r, 6, math.pi / 6), fill=c1)
        d.polygon(_pts(cx, cy, r * .6, 3, -math.pi / 2), fill=c2)
    else:           # crossed bars + dots
        for ang in (math.pi / 4, -math.pi / 4):
            ux, uy = math.cos(ang), math.sin(ang)
            vx, vy = -uy, ux
            d.polygon([(cx + ux * r + vx * 20, cy + uy * r + vy * 20), (cx + ux * r - vx * 20, cy + uy * r - vy * 20),
                       (cx - ux * r - vx * 20, cy - uy * r - vy * 20), (cx - ux * r + vx * 20, cy - uy * r + vy * 20)], fill=c1)
        for p in _pts(cx, cy, r + 5, 4, 0):
            d.ellipse([p[0] - 18, p[1] - 18, p[0] + 18, p[1] + 18], fill=c2)
    d.ellipse([cx - 62, cy - 62, cx + 62, cy + 62], fill=(250, 250, 245, 255), outline=c2, width=6)
    d.text((cx, cy), INITIALS[idx], font=F("bold", 64), fill=c1, anchor="mm")
    return im.resize((size, size), Image.LANCZOS)


def recolour(emb: Image.Image, shift_deg: int) -> Image.Image:
    arr = np.array(emb.convert("RGBA"))
    hsv = cv2.cvtColor(arr[..., :3], cv2.COLOR_RGB2HSV)
    hsv[..., 0] = (hsv[..., 0].astype(int) + shift_deg // 2) % 180
    out = arr.copy()
    out[..., :3] = cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB)
    return Image.fromarray(out, "RGBA")


def write_refs(emblems: list[Image.Image]) -> None:
    REFS.mkdir(exist_ok=True)
    entries = []
    for i, e in enumerate(emblems):
        p = REFS / f"emblem_{i:02d}.png"
        e.save(p)
        x, y, w, h = EMB_BOX
        entries.append({
            "id": f"emblem_{i:02d}", "name": f"{ISSUERS[i][0]} emblem", "issuer": ISSUERS[i][0], "issuer_hi": HINDI_ISSUERS[i],
            "image": f"refs/emblem_{i:02d}.png", "synthetic": True,
            "expected_layout": {"doc_type": "notice", "page_size_px": list(NOTICE_SIZE),
                                "bbox_px": [x, y, w, h],
                                "bbox_frac": [round(x / NOTICE_SIZE[0], 4), round(y / NOTICE_SIZE[1], 4),
                                              round(w / NOTICE_SIZE[0], 4), round(h / NOTICE_SIZE[1], 4)]},
        })
    (REFS / "refs.json").write_text(json.dumps(entries, indent=2, ensure_ascii=False), encoding="utf-8")
    write_seal_refs()


def seal_refs() -> list[dict]:
    """Reference seals (kind "seal"): the notice seal and the six certificate stamps (2 colours x 3 texts). Positions are where
    the generators place them (before their random +-14 degree rotation)."""
    specs = [("Specimen notice seal", seal_layer(80, (110, 40, 130)), "notice", NOTICE_SIZE, (170 - 82, 900 - 82))]
    for col, cn in (((170, 30, 40), "red"), ((30, 50, 150), "blue")):
        for t in ("VERIFIED", "RECEIVED", "APPROVED"):
            specs.append((f"Certificate stamp {t} ({cn})", seal_layer(75, col, t), "certificate", CERT_SIZE,
                          (STAMP_BOX[0] + 85 - 77, STAMP_BOX[1] + 85 - 77)))
    out = []
    for i, (name, lay, doc, size, (x, y)) in enumerate(specs):
        w, h = lay.size
        out.append({"id": f"seal_{i:02d}", "kind": "seal", "name": name, "image": f"refs/seal_{i:02d}.png", "synthetic": True,
                    "expected_layout": {"doc_type": doc, "page_size_px": list(size), "bbox_px": [x, y, w, h],
                                        "bbox_frac": [round(x / size[0], 4), round(y / size[1], 4), round(w / size[0], 4), round(h / size[1], 4)]},
                    "_layer": lay})
    return out


def write_seal_refs() -> None:
    """Add (or replace) the seal entries in refs/refs.json and write their PNGs. Does not touch emblems or the dataset."""
    entries = [e for e in json.loads((REFS / "refs.json").read_text(encoding="utf-8")) if e.get("kind", "emblem") != "seal"]
    for e in seal_refs():
        e.pop("_layer").save(REFS / Path(e["image"]).name)
        entries.append(e)
    (REFS / "refs.json").write_text(json.dumps(entries, indent=2, ensure_ascii=False), encoding="utf-8")


# --------------------------------------------------------------------------- UPI screenshot
UPI_W, UPI_H = 540, 960
UPI_LABELS = {"en": ["To", "UPI ID", "UTR / Transaction ID", "Date & time", "Status"],
              "hi": ["प्राप्तकर्ता", "यूपीआई आईडी", "लेन-देन संख्या", "दिनांक व समय", "स्थिति"]}


def draw_upi(rng, lang="en"):
    hi = lang == "hi"
    name = rng.choice(HINDI_NAMES if hi else NAMES)
    amount = rng.choice([250, 480, 1200, 1500, 2000, 3500, 5000, 7500, 12000, 25000])
    d = dict(payee=name, upi=upi_id(rng.choice(NAMES), rng), utr=utr(rng), date=rand_date(rng), amount=f"\u20b9{indian(amount)}")
    img = Image.new("RGB", (UPI_W, UPI_H), (243, 244, 249))
    dr = ImageDraw.Draw(img)
    dr.rectangle([0, 0, UPI_W, 110], fill=(40, 30, 100))
    dr.text((30, 55), "PayEasy", font=F("bold", 30), fill="white", anchor="lm")
    dr.text((UPI_W - 30, 55), "DEMO", font=F("reg", 18), fill=(200, 200, 240), anchor="rm")
    dr.ellipse([226, 150, 314, 238], fill=(36, 160, 90))
    dr.line([(246, 196), (264, 214), (296, 176)], fill="white", width=9)
    dr.text((270, 262), "भुगतान सफल" if hi else "Payment Successful", font=F("hib" if hi else "bold", 28), fill=(30, 30, 40), anchor="ma")
    dr.text((270, 310), d["amount"], font=F("bold", 64), fill=(20, 20, 30), anchor="ma")
    dr.rounded_rectangle([30, 420, UPI_W - 30, 840], radius=18, fill="white")
    fields = {}
    vals = [("payee", d["payee"], "hi" if hi else "reg", 24), ("upi", d["upi"], "reg", 22), ("utr", d["utr"], "reg", 24),
            ("date", d["date"], "reg", 22), ("status", "Success", "reg", 22)]
    for i, (key, val, fk, sz) in enumerate(vals):
        y = 440 + i * 76
        dr.text((60, y), UPI_LABELS[lang][i], font=F("hi" if hi else "reg", 17), fill=(120, 124, 140))
        pos = (60, y + 26)
        dr.text(pos, val, font=F(fk, sz), fill=(25, 25, 35))
        fields[key] = dict(text=val, xy=pos, anchor="la", fk=fk, size=sz, bg=(255, 255, 255), fill=(25, 25, 35))
    fields["amount"] = dict(text=d["amount"], xy=(270, 310), anchor="ma", fk="bold", size=64, bg=(243, 244, 249), fill=(20, 20, 30))
    dr.text((270, 880), "Powered by PayEasy (synthetic specimen)", font=F("reg", 15), fill=(150, 150, 160), anchor="ma")
    return img, fields


def new_value(field, spec, rng):
    t = spec["text"]
    if field == "amount":
        n = int(t.replace("\u20b9", "").replace(",", ""))
        return "\u20b9" + indian(rng.choice([n * 10, n * 100, max(n // 10, 10), n + rng.choice([500, 1000, 5000])]))
    if field == "payee":
        pool = HINDI_NAMES if spec["fk"] == "hi" else NAMES
        return rng.choice([x for x in pool if x != t])
    if field == "utr":
        return alter_digits(t, rng)
    if field == "date":
        return rand_date(rng)
    raise ValueError(field)


def forge_kw(forge, subtle=False):
    """patch_text keywords for a forgery plan entry (None / subtle -> identical rendering, no rescale, no snap)."""
    if not forge or subtle:
        return {}
    return dict(render=forge["frng"].choice(["ss", "ss", "aliased"]), scale=forge["scale"], align=forge["align"])


def make_upi(rng, lang, edits, subtle=False, forge=None):
    base, fields = draw_upi(rng, lang)
    base = jpeg_rt(base, 92)
    boxes = []
    for fld in edits:
        sp = fields[fld]
        new = new_value(fld, sp, rng)
        if subtle:  # same font, same JPEG level: should be almost invisible
            fn = F(sp["fk"], sp["size"])
            fo, q, blur = fn, 92, 0
        else:
            alt = {"reg": "alt", "bold": "altb", "hi": "hi"}[sp["fk"]]
            fo = F(sp["fk"], sp["size"])
            fn = F(alt, sp["size"] + (1 if alt != "hi" else 0))
            q, blur = rng.choice([60, 65, 70, 75]), 0.35
        boxes.append(patch_text(base, sp["xy"], sp["anchor"], sp["text"], new, fo, fn, sp["bg"], sp["fill"], q, blur,
                                **forge_kw(forge, subtle)))
    return base, boxes


# --------------------------------------------------------------------------- chat screenshot
CHAT_W, CHAT_H = 540, 800
CHAT_EN = [("in", "Did the money reach you?"), ("out", "Yes, received Rs {a} just now"),
           ("in", "Transfer ref {r1} {r2}"), ("out", "Please send me the receipt"),
           ("in", "Sent it on mail, check once"), ("out", "Got it, thanks a lot"), ("in", "Call me tomorrow")]
CHAT_HI = [("in", "पैसे मिल गए क्या?"), ("out", "हाँ, अभी Rs {a} मिले"),
           ("in", "संदर्भ संख्या {r1} {r2}"), ("out", "रसीद भेज दीजिए"),
           ("in", "मेल कर दिया है"), ("out", "मिल गया, धन्यवाद"), ("in", "कल फोन करना")]


def draw_chat(rng, lang="en"):
    hi = lang == "hi"
    amt = indian(rng.choice([1500, 2000, 3000, 4500, 6000, 8000]))
    msgs = [(s, t.format(a=amt, r1=rng.randint(1000, 9999), r2=rng.randint(1000, 9999))) for s, t in (CHAT_HI if hi else CHAT_EN)]
    img = Image.new("RGB", (CHAT_W, CHAT_H), (229, 221, 213))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, CHAT_W, 90], fill=(7, 94, 84))
    d.ellipse([20, 20, 70, 70], fill=(190, 200, 200))
    d.text((90, 45), rng.choice(HINDI_NAMES if hi else NAMES), font=F("hib" if hi else "bold", 24), fill="white", anchor="lm")
    d.rounded_rectangle([225, 105, 315, 133], radius=10, fill=(214, 233, 242))
    d.text((270, 119), "TODAY", font=F("reg", 13), fill=(80, 90, 100), anchor="mm")
    y, lines = 150, []
    for k, (side, text) in enumerate(msgs):
        fk = "hi" if hi else "reg"
        tw = d.textlength(text, font=F(fk, 20))
        bw, bh = int(tw) + 40, 64
        bx = 20 if side == "in" else CHAT_W - 20 - bw
        col = (255, 255, 255) if side == "in" else (220, 248, 198)
        d.rounded_rectangle([bx, y, bx + bw, y + bh], radius=12, fill=col)
        tm = f"{rng.randint(1, 12)}:{rng.randint(10, 59)} {rng.choice(['AM', 'PM'])}"
        d.text((bx + 16, y + 10), text, font=F(fk, 20), fill=(20, 20, 20))
        d.text((bx + bw - 12, y + bh - 8), tm, font=F("reg", 13), fill=(120, 130, 120), anchor="rd")
        lines.append(dict(text=text, xy=(bx + 16, y + 10), fk=fk, size=20, bg=col, time=tm,
                          tpos=(bx + bw - 12, y + bh - 8), digits=any(c.isdigit() for c in text)))
        y += bh + 16
    d.rectangle([0, 745, CHAT_W, CHAT_H], fill=(240, 240, 240))
    d.rounded_rectangle([14, 755, CHAT_W - 14, 790], radius=17, fill="white")
    return img, lines


def make_chat(rng, lang, mode, subtle=False, forge=None):
    base, lines = draw_chat(rng, lang)
    base = jpeg_rt(base, 92)
    if forge and mode == "text" and forge["scale"] > 1.0:   # a longer message would overflow its bubble
        forge["scale"] = round(1.0 / forge["scale"], 3)
    kw = forge_kw(forge, subtle)
    if mode == "time":
        ln = rng.choice(lines)
        fo = F("reg", 13)
        fn = fo if subtle else F("alt", 14)
        new = alter_digits(ln["time"], rng)
        box = patch_text(base, ln["tpos"], "rd", ln["time"], new, fo, fn, ln["bg"], (120, 130, 120),
                         92 if subtle else rng.choice([60, 70]), 0 if subtle else 0.3, pad=3, **kw)
    else:
        ln = rng.choice([l for l in lines if l["digits"]])
        fo = F(ln["fk"], 20)
        fn = fo if subtle else F("alt" if ln["fk"] == "reg" else "hi", 22 if ln["fk"] == "reg" else 19)
        new = alter_digits(ln["text"], rng)
        box = patch_text(base, ln["xy"], "la", ln["text"], new, fo, fn, ln["bg"], (20, 20, 20),
                         92 if subtle else rng.choice([60, 65, 70]), 0 if subtle else 0.3, **kw)
    return base, [box]


# --------------------------------------------------------------------------- notice
BODY_EN = ["It is hereby notified that the account holder named below is directed to appear",
           "in person with original identity documents on the date indicated for verification.",
           "Failure to comply may result in the matter being referred to the competent authority",
           "as per the applicable rules. This notice is issued for information and compliance.",
           "Kindly acknowledge receipt of this notice at the earliest."]
BODY_HI = ["सूचित किया जाता है कि नीचे उल्लिखित खाताधारक को सत्यापन हेतु",
           "मूल पहचान दस्तावेजों के साथ निर्धारित तिथि पर उपस्थित होना है।",
           "अनुपालन न करने पर मामला सक्षम प्राधिकारी को भेजा जा सकता है।",
           "यह सूचना जानकारी और अनुपालन हेतु जारी की गई है।",
           "कृपया इस सूचना की प्राप्ति की पावती शीघ्र दें।"]


def draw_signature(d, box, rng):
    x, y, w, h = box
    pts = [(x + i * w / 14, y + h / 2 + rng.randint(-h // 2, h // 2) * (0.4 + 0.6 * math.sin(i))) for i in range(15)]
    d.line(pts, fill=(25, 40, 120), width=3, joint="curve")


def seal_layer(r, color, text="SPECIMEN"):
    """The unrotated seal as an RGBA layer (also the reference image written to refs/)."""
    lay = Image.new("RGBA", (2 * r + 4, 2 * r + 4), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    c = r + 2
    d.ellipse([c - r, c - r, c + r, c + r], outline=color + (255,), width=5)
    d.ellipse([c - r + 12, c - r + 12, c + r - 12, c + r - 12], outline=color + (255,), width=2)
    pts = []
    for i in range(10):
        rr = r * 0.34 if i % 2 == 0 else r * 0.15
        pts.append((c + rr * math.cos(i * math.pi / 5 - math.pi / 2), c - r * 0.18 + rr * math.sin(i * math.pi / 5 - math.pi / 2)))
    d.polygon(pts, fill=color + (255,))
    d.text((c, c + r * 0.38), text, font=F("bold", max(12, r // 5)), fill=color + (255,), anchor="mm")
    return lay


def draw_seal(img, cx, cy, r, color, rng, text="SPECIMEN"):
    lay = seal_layer(r, color, text).rotate(rng.uniform(-14, 14), resample=Image.BICUBIC)
    img.paste(lay, (cx - r - 2, cy - r - 2), lay)


def draw_notice(rng, issuer_idx, lang="en"):
    hi = lang == "hi"
    img = Image.new("RGB", NOTICE_SIZE, (252, 252, 250))
    d = ImageDraw.Draw(img)
    emb = draw_emblem(issuer_idx, EMB_BOX[2])
    img.paste(emb, EMB_BOX[:2], emb)
    name, sub = ISSUERS[issuer_idx]
    W = NOTICE_SIZE[0]
    d.text((W // 2, 225), HINDI_ISSUERS[issuer_idx] if hi else name, font=F("hib" if hi else "bold", 32), fill=(20, 30, 70), anchor="ma")
    d.text((W // 2, 272), "कार्यालय आदेश" if hi else sub, font=F("hi" if hi else "reg", 20), fill=(70, 70, 80), anchor="ma")
    d.line([(60, 315), (W - 60, 315)], fill=PALETTES[issuer_idx][0], width=3)
    d.text((W // 2, 345), "सूचना" if hi else "NOTICE", font=F("hib" if hi else "bold", 28), fill=(30, 30, 40), anchor="ma")
    d.text((70, 405), f"No. {INITIALS[issuer_idx]}/2026/{rng.randint(100, 999)}", font=F("reg", 20), fill=(30, 30, 40))
    d.text((W - 70, 405), f"{rng.randint(1, 28):02d}/{rng.randint(1, 12):02d}/2026", font=F("reg", 20), fill=(30, 30, 40), anchor="ra")
    for i, line in enumerate(BODY_HI if hi else BODY_EN):
        d.text((70, 470 + i * 40), line, font=F("hi", 21) if hi else F("reg", 17), fill=(40, 40, 50))
    d.text((70, 720), ("खाताधारक: " if hi else "Account holder: ") + rng.choice(HINDI_NAMES if hi else NAMES),
           font=F("hi" if hi else "reg", 21), fill=(40, 40, 50))
    draw_seal(img, 170, 900, 80, (110, 40, 130), rng)
    draw_signature(d, (520, 860, 180, 60), rng)
    d.line([(500, 935), (W - 60, 935)], fill=(60, 60, 70), width=1)
    d.text((W - 60, 945), "अधिकृत हस्ताक्षरकर्ता" if hi else "Authorised Signatory", font=F("hi" if hi else "reg", 17), fill=(70, 70, 80), anchor="ra")
    d.text((W // 2, 1075), "SYNTHETIC SPECIMEN - NOT A REAL DOCUMENT", font=F("reg", 14), fill=(160, 160, 170), anchor="ma")
    return img


def make_notice_tampered(rng, issuer_idx, lang, how, forge=None):
    base = jpeg_rt(draw_notice(rng, issuer_idx, lang), 92)
    x, y, w, h = EMB_BOX
    orig = draw_emblem(issuer_idx, w)
    if how == "swap":
        new = draw_emblem((issuer_idx + rng.randint(2, 6)) % 8, w - rng.choice([0, 2, 4]))
    else:
        new = recolour(orig, rng.choice([60, 90, 120, 180, 240]))
    s_ = forge["scale"] if forge else 1.0
    if s_ != 1.0:  # resampled before pasting: interpolation traces remain
        new = new.resize((round(new.width * s_), round(new.height * s_)), Image.BICUBIC)
    ex = max(0, (new.width - w + 1) // 2)
    bx0, by0, bx1, by1 = x - ex, y - ex, x + w + ex, y + h + ex
    if forge and forge["align"]:  # snap the patch to the 8x8 JPEG grid
        bx0, by0, bx1, by1 = bx0 & ~7, by0 & ~7, (bx1 + 7) & ~7, (by1 + 7) & ~7
    patch = Image.new("RGB", (bx1 - bx0, by1 - by0), (252, 252, 250))
    patch.paste(new, ((patch.width - new.width) // 2, (patch.height - new.height) // 2), new)
    patch = jpeg_rt(patch.filter(ImageFilter.GaussianBlur(0.4)), rng.choice([60, 65, 70, 75]))
    base.paste(patch, (bx0, by0))
    return base, [(bx0, by0, bx1 - bx0, by1 - by0)]


# --------------------------------------------------------------------------- stamped certificate (copy-move)
CERT_SIZE = (800, 600)
STAMP_BOX = (540, 400, 170, 170)
SIG_BOX = (90, 430, 220, 80)


def draw_cert(rng):
    img = Image.new("RGB", CERT_SIZE, (253, 253, 250))
    d = ImageDraw.Draw(img)
    d.rectangle([14, 14, CERT_SIZE[0] - 14, CERT_SIZE[1] - 14], outline=(90, 90, 110), width=3)
    d.text((CERT_SIZE[0] // 2, 50), rng.choice(["CERTIFICATE OF VERIFICATION", "RECEIPT OF DEPOSIT", "NO-DUES CERTIFICATE"]),
           font=F("bold", 32), fill=(30, 30, 50), anchor="ma")
    lines = ["This is to certify that the documents submitted by the applicant",
             "have been examined and found in order on the date shown below.",
             "Reference: REF-%d. Amount: Rs %s." % (rng.randint(1000, 9999), indian(rng.randint(1, 90) * 1000)),
             "The undersigned confirms receipt of the stated particulars.",
             "Issued on request without prejudice to any other record."]
    for i, line in enumerate(lines):
        d.text((70, 130 + i * 36), line, font=F("reg", 22), fill=(40, 40, 50))
    draw_signature(d, SIG_BOX, rng)
    d.line([(90, 520), (310, 520)], fill=(60, 60, 70), width=1)
    d.text((90, 530), "Signatory", font=F("reg", 17), fill=(70, 70, 80))
    col = rng.choice([(170, 30, 40), (30, 50, 150)])
    draw_seal(img, STAMP_BOX[0] + 85, STAMP_BOX[1] + 85, 75, col, rng, text=rng.choice(["VERIFIED", "RECEIVED", "APPROVED"]))
    return img


def make_copy_move(rng, what, forge=None):
    img = draw_cert(rng)
    src = STAMP_BOX if what == "stamp" else SIG_BOX
    x, y, w, h = src
    dx = rng.randint(335, 360) if what == "stamp" else rng.randint(330, 380)
    dy = rng.randint(335, 365) if what == "stamp" else rng.randint(325, 345)
    mode = forge["mode"] if forge else "resave"
    if mode == "nosave":       # the page already carries a JPEG history; the clone keeps (or shifts) its 8x8 phase
        img = jpeg_rt(img, 92)
        if forge["align"]:
            dx, dy = x - 8 * round((x - dx) / 8), y - 8 * round((y - dy) / 8)
    arr = np.array(img)
    region = arr[y:y + h, x:x + w]
    s_ = forge["scale"] if mode == "resample" else 1.0
    if s_ != 1.0:
        region = cv2.resize(region, (round(w * s_), round(h * s_)), interpolation=cv2.INTER_CUBIC)
    ph, pw = region.shape[:2]
    arr[dy:dy + ph, dx:dx + pw] = region
    return Image.fromarray(arr), [(dx, dy, pw, ph)], (x, y, w, h)


# --------------------------------------------------------------------------- PDFs
PDF_W, PDF_H = 595, 842


def pdf_date(dt: datetime) -> str:
    return dt.strftime("D:%Y%m%d%H%M%S") + "+05'30'"


def rand_pdf_dt(rng) -> datetime:
    return datetime(2025, 1, 5, 8, 0) + timedelta(days=rng.randint(0, 600), minutes=rng.randint(0, 600))


def make_pdf(path: Path, rng, kind: str, created: datetime, modified: datetime | None = None):
    amount = rng.choice([1500, 4200, 12500, 18000, 36500, 72000])
    payee = rng.choice(NAMES)
    date = created.strftime("%d/%m/%Y")
    c = rl_canvas.Canvas(str(path), pagesize=(PDF_W, PDF_H), pageCompression=0, invariant=1)
    # reportlab formats the Info dict's CreationDate then ModDate through this callback (verified in main()).
    stamps = iter([pdf_date(created), pdf_date(modified or created)] * 4)
    c.setDateFormatter(lambda *_: next(stamps))
    c.setTitle(f"Synthetic {kind}")
    c.setAuthor("Synthetic Issuer")
    c.setFont("Helvetica-Bold", 20)
    c.drawString(60, 780, {"receipt": "Payment Receipt", "invoice": "Tax Invoice", "notice": "Demand Notice"}[kind])
    c.setFont("Helvetica", 10)
    c.drawString(60, 760, "Synthetic specimen - not a real document")
    rows = [("Reference No.", f"SYN-{rng.randint(100000, 999999)}"), ("Date", date), ("Payee", payee),
            ("Account No.", "XXXXXXXX%04d" % rng.randint(0, 9999)), ("Amount", f"Rs. {indian(amount)}.00"),
            ("Amount in words", words(amount).capitalize() + " rupees only")]
    pos = {}
    for i, (lab, val) in enumerate(rows):
        y = 700 - i * 30
        c.setFont("Helvetica", 12)
        c.drawString(60, y, lab)
        c.setFont("Helvetica-Bold", 12)
        c.drawString(200, y, val)
        pos[lab] = (200, y, val)
    c.setFont("Helvetica", 9)
    c.drawString(60, 60, "Computer generated document (synthetic).")
    c.save()
    return dict(amount=amount, payee=payee, date=date, pos=pos)


def pdf_bbox(pos_entry, size=12):
    """x, y(top-left origin, PDF points), w, h of a drawn value string."""
    from reportlab.pdfbase.pdfmetrics import stringWidth
    x, y, val = pos_entry
    return (x, PDF_H - y - size, int(stringWidth(val, "Helvetica-Bold", size)) + 1, size + 3)


def edit_pdf_incremental(path: Path, old: str, new: str, producer: str | None, modified: datetime) -> None:
    """Edit a text string in the page stream and append the change as an incremental update."""
    w = PdfWriter(str(path), incremental=True)
    page = w.pages[0]
    obj = page.get_contents()
    data = obj.get_data()
    needle = ("(" + old + ")").encode("latin-1")
    if needle not in data:
        raise RuntimeError(f"{old!r} not found in content stream of {path.name}")
    # a NEW content stream referenced from the page: modifying the old stream in place is not written by an
    # incremental save, which would leave the visible text unchanged
    stream = StreamObject()
    stream.set_data(data.replace(needle, ("(" + new + ")").encode("latin-1")))
    page[NameObject("/Contents")] = w._add_object(stream)
    meta = {"/ModDate": pdf_date(modified)}
    if producer:
        meta["/Producer"] = producer
    w.add_metadata(meta)
    w.write(str(path))


# --------------------------------------------------------------------------- orchestration
def main(seed: int, split_name: str | None = None, subset: int | None = None, refs: bool = True) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for p in list(OUT.glob("*.jpg")) + list(OUT.glob("*.pdf")):
        p.unlink()
    if refs:   # held-out sets must not rewrite the reference emblems/seals
        write_refs([draw_emblem(i) for i in range(8)])

    recs: list[dict] = []
    counters: dict = {}

    def R(*parts):
        return random.Random("-".join(str(x) for x in (seed,) + parts))

    def name(prefix, label, ext="jpg"):
        n = counters[(prefix, label)] = counters.get((prefix, label), 0) + 1
        return f"{prefix}_{label}_{n:02d}.{ext}"

    def add(file, tampered, ttype, boxes, kind, notes=""):
        recs.append(dict(file=file, is_tampered=int(tampered), tamper_type=ttype, bbox=fmt_boxes(boxes) if boxes else "",
                         kind=kind, notes=notes))

    # ---- metadata plan (deterministic; exact fractions so Module C is not trivially perfect)
    def sample_set(n, k, tag):
        return set(random.Random(f"{seed}-plan-{tag}").sample(range(n), k))

    N_GEN, N_SHOT, N_TAM, N_PDF = 25, 15, 23, 5  # genuine rasters, genuine screenshots, tampered rasters (non-subtle), genuine PDFs
    gen_phone = sample_set(N_GEN, round(N_GEN * 0.5), "gen_phone")      # ~50% of genuine images: phone EXIF
    gen_soft = sample_set(N_SHOT, round(N_SHOT * 0.2), "gen_soft")      # ~20% of genuine screenshots: benign Software tag
    tam_strip = sample_set(N_TAM, round(N_TAM * 0.4), "tam_strip")      # ~40% of tampered images: EXIF stripped
    pdf_resave = sample_set(N_PDF, 2, "pdf_resave")                     # 2 of 5 genuine PDFs: legit re-save (ModDate > CreationDate)
    cnt = dict(gen=0, shot=0, tam=0, kept=0)

    def genuine_exif(rng, screenshot):
        i, cnt["gen"] = cnt["gen"], cnt["gen"] + 1
        spec = {}
        if i in gen_phone:
            make, model = rng.choice(PHONES)
            dt = rand_dt(rng).strftime(EXIF_FMT)
            er = random.Random(f"{seed}-exposure-{model}-{dt}")   # own RNG: no shift in the content RNG stream
            spec.update(make=make, model=model, dt_orig=dt, dt_mod=dt,
                        exposure=(1, er.choice([30, 60, 100, 120, 250, 500, 1000])),
                        fnumber=er.choice([(16, 10), (18, 10), (20, 10), (22, 10), (24, 10)]),
                        iso=er.choice([50, 64, 100, 125, 200, 400, 800]),
                        focal=er.choice([(424, 100), (554, 100), (600, 100), (690, 100)]))
        if screenshot:
            j, cnt["shot"] = cnt["shot"], cnt["shot"] + 1
            if j in gen_soft:
                spec["software"] = rng.choice(BENIGN_SW)
                spec.setdefault("dt_mod", rand_dt(rng).strftime(EXIF_FMT))
        return spec or None

    def tampered_exif(rng):
        i, cnt["tam"] = cnt["tam"], cnt["tam"] + 1
        if i in tam_strip:
            return None
        k, cnt["kept"] = cnt["kept"], cnt["kept"] + 1
        orig = rand_dt(rng)
        spec = {"software": rng.choice(EDITORS), "dt_orig": orig.strftime(EXIF_FMT),
                "dt_mod": (orig + timedelta(days=rng.randint(1, 20), minutes=rng.randint(5, 600))).strftime(EXIF_FMT)}
        if k % 3 == 0:  # original phone tags survived the edit
            spec["make"], spec["model"] = rng.choice(PHONES)
        return spec

    # ---- forgery-method plan: ~40% no final re-save (alternating 8x8-aligned / offset patches),
    #      ~30% patch resampled 0.9-1.1x then re-saved, ~30% single final re-save (hard). Separate RNG per file.
    def plan_modes(group, n):
        r = random.Random(f"{seed}-forgeplan-{group}")
        modes = ["nosave"] * round(n * .4) + ["resample"] * round(n * .3)
        modes += ["resave"] * (n - len(modes))
        r.shuffle(modes)
        out, k = [], 0
        for m in modes:
            if m == "nosave":
                k += 1
            out.append(dict(mode=m, align=(m == "nosave" and k % 2 == 0)))
        return out

    def forge_for(group, i, plan):
        fr = R("forge", group, i)
        fg = dict(plan[i], frng=fr)
        fg["scale"] = round(fr.choice([fr.uniform(.90, .96), fr.uniform(1.04, 1.10)]), 3) if fg["mode"] == "resample" else 1.0
        return fg

    def fnote(fg):
        return {"nosave": "forge=nosave-" + ("aligned8" if fg["align"] else "offset-grid") + " (patch at other JPEG quality, saved at same q92)",
                "resample": f"forge=resample(x{fg['scale']:.2f})+final re-save",
                "resave": "forge=resave (expected hard: one final re-save hides the history)"}[fg["mode"]]

    def tex(spec):  # note text for a tampered image
        return "exif=" + ("stripped" if spec is None else describe_exif(spec))

    # ---- genuine
    for i in range(8):  # UPI screenshots (2 Hindi)
        rng = R("upi_g", i)
        lang = "hi" if i in (2, 6) else "en"
        img, _ = draw_upi(rng, lang)
        f = name("upi", "genuine")
        q = rng.choice([88, 90, 92, 94])
        sp = genuine_exif(rng, True)
        save_jpeg(jpeg_rt(img, 92), OUT / f, q, sp)
        add(f, 0, "none", None, "upi", f"genuine UPI screenshot lang={lang}; exif={describe_exif(sp)}")
    for i in range(4):  # chats (1 Hindi)
        rng = R("chat_g", i)
        lang = "hi" if i == 3 else "en"
        img, _ = draw_chat(rng, lang)
        f = name("chat", "genuine")
        q = rng.choice([88, 90, 92])
        sp = genuine_exif(rng, True)
        save_jpeg(jpeg_rt(img, 92), OUT / f, q, sp)
        add(f, 0, "none", None, "chat", f"genuine chat lang={lang}; exif={describe_exif(sp)}")
    for i in range(5):  # notices (1 Hindi)
        rng = R("notice_g", i)
        lang = "hi" if i == 4 else "en"
        f = name("notice", "genuine")
        q = rng.choice([90, 92])
        sp = genuine_exif(rng, False)
        save_jpeg(jpeg_rt(draw_notice(rng, i, lang), 92), OUT / f, q, sp)
        add(f, 0, "none", None, "notice", f"genuine notice issuer={i} lang={lang}; exif={describe_exif(sp)}")
    for i in range(3):  # stamped certificates
        rng = R("cert_g", i)
        f = name("cert", "genuine")
        sp = genuine_exif(rng, False)
        save_jpeg(jpeg_rt(draw_cert(rng), 92), OUT / f, 90, sp)
        add(f, 0, "none", None, "cert", f"genuine stamped certificate (one stamp); exif={describe_exif(sp)}")
    for i in range(5):  # genuine, re-saved at low JPEG quality (false-alarm test)
        rng = R("lowq", i)
        src = ["upi", "upi", "chat", "notice", "cert"][i]
        img = {"upi": lambda: draw_upi(rng, "en")[0], "chat": lambda: draw_chat(rng, "en")[0],
               "notice": lambda: draw_notice(rng, 5 + i % 3, "en"), "cert": lambda: draw_cert(rng)}[src]()
        q = rng.choice([25, 30, 35, 40, 45])
        img = jpeg_rt(img, 92)
        if i % 2 == 1:  # also downscaled, like a forwarded copy
            img = img.resize((int(img.width * .85), int(img.height * .85)), Image.LANCZOS)
        f = name(src, "lowq")
        sp = genuine_exif(rng, src in ("upi", "chat"))
        save_jpeg(img, OUT / f, q, sp)
        add(f, 0, "none", None, src,
            f"genuine re-saved at JPEG q={q}" + (" and downscaled" if i % 2 else "") + f"; exif={describe_exif(sp)}")
    for i in range(5):  # PDFs (2 are legitimately re-saved later: ModDate > CreationDate)
        rng = R("pdf_g", i)
        created = rand_pdf_dt(rng)
        modified = created + timedelta(days=rng.randint(2, 45), minutes=rng.randint(5, 600)) if i in pdf_resave else None
        f = name("pdf", "genuine", "pdf")
        make_pdf(OUT / f, rng, ["receipt", "invoice", "notice", "receipt", "invoice"][i], created, modified)
        add(f, 0, "none", None, "pdf", f"genuine reportlab PDF; created={created:%Y-%m-%d}"
            + (f"; legit re-save ModDate={modified:%Y-%m-%d}" if modified else "; ModDate=CreationDate"))

    # ---- tampered
    upi_edits = [["amount"], ["amount"], ["payee"], ["payee"], ["utr"], ["amount", "utr"], ["amount", "payee"], ["utr", "date"]]
    plan_upi = plan_modes("upi", len(upi_edits))
    for i, ed in enumerate(upi_edits):
        rng = R("upi_t", i)
        lang = "hi" if i == 3 else "en"
        fg = forge_for("upi", i, plan_upi)
        img, boxes = make_upi(rng, lang, ed, forge=fg)
        f = name("upi", "edit")
        q = 92 if fg["mode"] == "nosave" else rng.choice([85, 88, 90])
        sp = tampered_exif(rng)
        save_jpeg(img, OUT / f, q, sp)
        add(f, 1, "upi_edit", boxes, "upi", f"edited {'+'.join(ed)} lang={lang}; {fnote(fg)}; {tex(sp)}")
    plan_chat = plan_modes("chat", 4)
    for i, mode in enumerate(["text", "text", "time", "time"]):
        rng = R("chat_t", i)
        lang = "hi" if i == 1 else "en"
        fg = forge_for("chat", i, plan_chat)
        img, boxes = make_chat(rng, lang, mode, forge=fg)
        f = name("chat", "edit")
        q = 92 if fg["mode"] == "nosave" else rng.choice([85, 88, 90])
        sp = tampered_exif(rng)
        save_jpeg(img, OUT / f, q, sp)
        add(f, 1, "chat_edit", boxes, "chat", f"altered message {mode} lang={lang}; {fnote(fg)}; {tex(sp)}")
    plan_notice = plan_modes("notice", 6)
    for i in range(6):
        rng = R("notice_t", i)
        how = "swap" if i < 3 else "recolour"
        lang = "hi" if i == 2 else "en"
        fg = forge_for("notice", i, plan_notice)
        img, boxes = make_notice_tampered(rng, i + 2 if i + 2 < 8 else 0, lang, how, forge=fg)
        f = name("notice", "swap" if how == "swap" else "recolour")
        q = 92 if fg["mode"] == "nosave" else rng.choice([85, 88, 90])
        sp = tampered_exif(rng)
        save_jpeg(img, OUT / f, q, sp)
        add(f, 1, "emblem_swap" if how == "swap" else "emblem_recolour", boxes, "notice",
            f"emblem {how}; lang={lang}; {fnote(fg)}; {tex(sp)}")
    plan_cm = plan_modes("cm", 5)
    for i, what in enumerate(["stamp", "stamp", "stamp", "signature", "signature"]):
        rng = R("cm", i)
        fg = forge_for("cm", i, plan_cm)
        img, boxes, src = make_copy_move(rng, what, forge=fg)
        f = name("cert", "copymove")
        q = 92 if fg["mode"] == "nosave" else rng.choice([88, 90, 92])
        sp = tampered_exif(rng)
        save_jpeg(img, OUT / f, q, sp)
        add(f, 1, "copy_move", boxes, "cert", f"cloned {what}; source bbox={' '.join(map(str, src))}; {fnote(fg)}; {tex(sp)}")
    pdf_jobs = [("amount", "Amount"), ("amount", "Amount"), ("amount", "Amount"), ("payee", "Payee"), ("date", "Date")]
    producers = ["Adobe Acrobat Pro 24.1", None, "Microsoft Word", None, "iLovePDF"]
    for i, (what, lab) in enumerate(pdf_jobs):
        rng = R("pdf_t", i)
        created = rand_pdf_dt(rng)
        modified = created + timedelta(days=rng.randint(3, 60), minutes=rng.randint(5, 600))
        f = name("pdf", "incremental", "pdf")
        d = make_pdf(OUT / f, rng, ["receipt", "invoice", "notice", "receipt", "invoice"][i], created)
        x, y, val = d["pos"][lab]
        if what == "amount":
            new = f"Rs. {indian(d['amount'] * rng.choice([2, 5, 10]))}.00"
        elif what == "payee":
            new = rng.choice([n for n in NAMES if n != d["payee"]])
        else:
            new = alter_digits(d["date"], rng)
        edit_pdf_incremental(OUT / f, val, new, producers[i], modified)
        new_vis = new
        add(f, 1, "pdf_incremental", [pdf_bbox(d["pos"][lab])], "pdf",
            f"{what} edited via incremental update; bbox in PDF points, top-left origin; producer={producers[i]}; "
            f"created={created:%Y-%m-%d}; ModDate={modified:%Y-%m-%d}")
        recs[-1]["_new"] = new_vis
    # ---- 2 deliberately subtle forgeries (expected misses)
    rng = R("subtle", 0)
    img, boxes = make_upi(rng, "en", ["utr"], subtle=True)
    f = name("upi", "subtle")
    save_jpeg(img, OUT / f, 92)
    add(f, 1, "subtle", boxes, "upi", "EXPECTED MISS: UTR digit changed, same font and JPEG level, no EXIF")
    rng = R("subtle", 1)
    img, boxes = make_chat(rng, "en", "text", subtle=True)
    f = name("chat", "subtle")
    save_jpeg(img, OUT / f, 92)
    add(f, 1, "subtle", boxes, "chat", "EXPECTED MISS: message digit changed, same font and JPEG level, no EXIF")
    assert (cnt["gen"], cnt["shot"], cnt["tam"]) == (N_GEN, N_SHOT, N_TAM), cnt  # plan sizes match what was generated

    # ---- stratified split: tune/dev 50/50 (by is_tampered + tamper_type + kind), or - with split_name - one held-out set
    #      (optionally a stratified subset of ~`subset` files; the unselected files are deleted)
    srng = random.Random(f"{seed}-split")
    groups: dict = {}
    for r in recs:
        groups.setdefault((r["is_tampered"], r["tamper_type"], r["kind"]), []).append(r)
    toggle = 0
    keep: list = []
    for key in sorted(groups):
        g = sorted(groups[key], key=lambda r: r["file"])
        srng.shuffle(g)
        if split_name:
            n = len(g) if not subset else max(1, round(len(g) * subset / len(recs)))
            for r in g[:n]:
                r["split"] = split_name
            keep += g[:n]
            for r in g[n:]:
                (OUT / r["file"]).unlink()
            continue
        for i, r in enumerate(g):
            r["split"] = "tune" if (i + toggle) % 2 == 0 else "dev"
        toggle = (toggle + len(g)) % 2  # odd-sized groups alternate who gets the extra file
    if split_name:
        recs[:] = keep

    recs.sort(key=lambda r: r["file"])
    with LABELS.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["file", "is_tampered", "tamper_type", "bbox", "split", "kind", "notes"], extrasaction="ignore")
        w.writeheader()
        w.writerows(recs)

    # ---- sanity: everything opens, incremental PDFs have 2+ %%EOF, metadata plan was honoured
    stats = Counter()
    for r in recs:
        p = OUT / r["file"]
        g = "tampered" if r["is_tampered"] else "genuine"
        if r["file"].endswith(".pdf"):
            assert len(PdfReader(str(p)).pages) == 1 and pymupdf.open(str(p)).page_count == 1
            eofs = p.read_bytes().count(b"%%EOF")
            assert (eofs >= 2) == (r["tamper_type"] == "pdf_incremental"), (r["file"], eofs)
            if r["tamper_type"] == "pdf_incremental":
                txt = pymupdf.open(str(p))[0].get_text()
                assert r["_new"] in txt, (r["file"], "edit not visible")
            meta = PdfReader(str(p)).metadata
            c, m = meta.creation_date, meta.modification_date
            assert c and m and 2025 <= c.year <= 2026 and m >= c, (r["file"], c, m)
            stats[g, "pdf"] += 1
            stats[g, "pdf ModDate > CreationDate"] += m > c
        else:
            with Image.open(p) as im:
                ex = im.getexif()
                im.verify()
            stats[g, "image"] += 1
            stats[g, "image with any EXIF"] += bool(ex)
            stats[g, "image with camera Make/Model"] += bool(ex.get(0x010F))
            stats[g, "image with Software tag"] += bool(ex.get(0x0131))
            stats[g, "image EXIF stripped (none)"] += not ex
    report(recs, stats)


def report(recs, stats=None):
    print(f"{len(recs)} files -> {OUT}\n\nBy type (is_tampered / tamper_type / kind):")
    c = Counter((r["is_tampered"], r["tamper_type"], r["kind"]) for r in recs)
    for k in sorted(c):
        print(f"  {k[0]}  {k[1]:<16} {k[2]:<7} {c[k]:>3}")
    splits = sorted({r["split"] for r in recs})
    print("\nBy tamper_type x split:")
    c2 = Counter((r["tamper_type"], r["split"]) for r in recs)
    for t in sorted({r["tamper_type"] for r in recs}):
        print(f"  {t:<16} " + " ".join(f"{sp}={c2[(t, sp)]:<3}" for sp in splits))
    c3 = Counter((r["split"], r["is_tampered"]) for r in recs)
    print("\nSplit totals: " + " | ".join(f"{sp}={c3[(sp, 0)] + c3[(sp, 1)]} (genuine {c3[(sp, 0)]}, tampered {c3[(sp, 1)]})" for sp in splits))
    if stats:
        print("\nMetadata as written to disk:")
        for g in ("genuine", "tampered"):
            for k in sorted({k for gg, k in stats if gg == g}):
                print(f"  {g:<9} {k:<32} {stats[g, k]}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", help="output folder (default data/synthetic)")
    ap.add_argument("--labels", help="labels csv (default data/labels.csv)")
    ap.add_argument("--split-name", help="label every file with this split (e.g. heldout) instead of the tune/dev split")
    ap.add_argument("--subset", type=int, help="with --split-name: keep a stratified subset of about this many files")
    ap.add_argument("--no-refs", action="store_true", help="do not rewrite refs/ (use for held-out sets)")
    a = ap.parse_args()
    if a.out:
        OUT = Path(a.out) if Path(a.out).is_absolute() else ROOT / a.out
    if a.labels:
        LABELS = Path(a.labels) if Path(a.labels).is_absolute() else ROOT / a.labels
    main(a.seed, a.split_name, a.subset, refs=not a.no_refs)
