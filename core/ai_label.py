"""Read the labels that AI tools write into image files: IPTC / C2PA "digital source type", Stable Diffusion settings, generator names.
A label is a statement stored in the file (its signature is not verified here). No label proves nothing: messaging apps and screenshots remove them."""
from __future__ import annotations

import re
import struct
import zlib
from pathlib import Path

GENERATORS = ["midjourney", "dall-e", "dall·e", "stable diffusion", "adobe firefly", "novelai", "comfyui", "invokeai", "automatic1111", "leonardo.ai", "ideogram", "dreamstudio"]


def _inflate(b: bytes) -> bytes:
    try:
        return zlib.decompressobj().decompress(b, 4_000_000)
    except zlib.error:
        return b""


def metadata_bytes(data: bytes) -> bytes:
    """Only the metadata parts of a JPEG or PNG, never the picture data, so that chance byte patterns cannot match."""
    out = []
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 4 <= len(data) and data[i] == 0xFF:
            m, n = data[i + 1], struct.unpack(">H", data[i + 2:i + 4])[0]
            if m == 0xDA:
                break
            if 0xE1 <= m <= 0xEF or m == 0xFE:
                out.append(data[i + 4:i + 2 + n])
            i += 2 + max(n, 2)
    elif data[:8] == b"\x89PNG\r\n\x1a\n":
        i = 8
        while i + 12 <= len(data):
            n, kind = struct.unpack(">I", data[i:i + 4])[0], data[i + 4:i + 8]
            body = data[i + 8:i + 8 + n]
            if kind in (b"tEXt", b"iTXt", b"zTXt", b"eXIf", b"caBX"):
                out.append(kind + b" " + body)
                z = body.find(b"\x78")
                if kind in (b"iTXt", b"zTXt") and z >= 0:
                    out.append(_inflate(body[z:]))
            i += 12 + n
    return b"\n".join(out)


def scan_bytes(data: bytes) -> list[tuple[str, str]]:
    """[(kind, explanation)], kind = 'made' | 'edited' | 'credentials'."""
    md = metadata_bytes(data)
    if not md:
        return []
    text = md.decode("latin-1") + "\n" + md.replace(b"\x00", b"").decode("latin-1")     # the second copy catches UTF-16 text
    low, out = text.lower(), []
    if "compositeWithTrainedAlgorithmicMedia" in text:
        out.append(("edited", "The file's own label says that part of the picture was made with AI (compositeWithTrainedAlgorithmicMedia). Phones also write this after AI touch-ups."))
    if re.search(r"(?<![A-Za-z])trainedAlgorithmicMedia", text):
        out.append(("made", "The file's own label says that the picture was made by AI (trainedAlgorithmicMedia)."))
    if re.search(r"steps:\s*\d+.{0,200}sampler", low, re.S) or ('"class_type"' in low and "sampler" in low) or "invokeai_metadata" in low:
        out.append(("made", "The file contains the settings of an AI image generator (steps and sampler)."))
    name = next((g for g in GENERATORS if g in low or g.encode().decode("latin-1") in low), None)
    if name:
        out.append(("made", f"The file's metadata names an AI image generator ({name})."))
    if not out and "c2pa" in low:
        out.append(("credentials", "The file has Content Credentials (C2PA), but they do not mention AI. Cameras and editing software write them too."))
    return out


def scan(path) -> list[tuple[str, str]]:
    return scan_bytes(Path(path).read_bytes())


def checks(path) -> list[tuple[float, str, str, str]]:
    """The same as Module C findings: (score, reason, evidence_ref, type)."""
    rows = {"made": (0.8, "[HIGH]", "ai_made_label"), "edited": (0.5, "[MEDIUM]", "ai_edited_label"), "credentials": (0.0, "[INFO]", "content_credentials")}
    return [(rows[k][0], f"{rows[k][1]} {why}", "AI label", rows[k][2]) for k, why in scan(path)][:2]
