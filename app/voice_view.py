"""The analysis screen of the Voice check page: verdict, playable waveforms coloured by the AI check, and meters. Plain HTML, works offline."""
from __future__ import annotations

import base64
import io
import json
import wave
from html import escape

import numpy as np

from core import speaker, voice

BARS = 150
VERDICTS = {      # AI check alone, when there is no recording to compare with
    "ai": ("bad", "Possible AI voice", "This voice shows signs of being made by software."),
    "unclear": ("warn", "Undecided", "The result lies between the real and the AI voices in our tests."),
    "noisy": ("warn", "Too noisy to be sure", "No sign of an AI voice was found, but background noise can hide one."),
    "none": ("ok", "No sign of an AI voice", "This does not prove that the voice is genuine."),
}
MIMIC_STEPS = ["Request the call and location records of the calling number.", "Take a voice sample of the suspected caller, as the law allows, saying the same words as in the recording.", "Get the original recording and the phone that made it. A lab may refuse a copy.", "Send all of them to the forensic lab with this report."]
STEPS = {
    "bad": ["Get the original file from the phone it was received on, not a forwarded copy.", "Send the recording to the forensic lab with this report.",
            "Request call records for that time: was there a call from this number?", "Call the person back on a number you already know."],
    "warn": ["Ask for the original file or a longer, clearer recording.", "Add a known genuine recording of the person, if you have not.", "Check the call records for that time.", "Send it to the forensic lab if the case depends on it."],
    "ok": ["Do not treat this as proof: very good or re-recorded clones can be missed.", "Check that the time and number fit the call records.", "Keep the original file with its SHA-256."],
}


def level_at(parts: list, window: float, t: float) -> float:
    q = [p for s, p in parts if s <= t < s + window]
    return float(np.mean(q)) if q else 0.0


def track(x: np.ndarray, r: dict) -> dict:
    """Bar heights and AI levels along the recording, and the sound for the player."""
    m = max(len(x) // BARS, 1)
    a = np.array([np.sqrt((x[i * m:(i + 1) * m] ** 2).mean()) if len(x[i * m:(i + 1) * m]) else 0 for i in range(BARS)])
    h = (a / (np.percentile(a, 98) + 1e-9)).clip(.04, 1) ** .75
    sec = len(x) / voice.RATE
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setparams((1, 2, voice.RATE, 0, "NONE", ""))
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return dict(h=[round(float(v), 3) for v in h], q=[round(level_at(r["parts"], r["window"], (i + .5) / BARS * sec), 3) for i in range(BARS)], s=round(sec, 2),
                a="data:audio/wav;base64," + base64.b64encode(b.getvalue()).decode())


def meter(title, value, text, zones, low, high):
    """zones: [(end 0-1, colour)]"""
    p, bars = 0, ""
    for end, col in zones:
        bars += f'<i style="left:{p * 100}%;width:{(end - p) * 100}%;background:{col}"></i>'
        p = end
    return (f'<div class="m"><div class="mt"><span>{title}</span><b>{text}</b></div><div class="bar">{bars}<u style="left:{min(max(value, .01), .99) * 100:.1f}%"></u></div>'
            f'<div class="ends"><span>{low}</span><span>{high}</span></div></div>')


CSS = """
*{box-sizing:border-box;margin:0}body{font-family:"IBM Plex Sans","Segoe UI Variable Text","Segoe UI",system-ui,sans-serif;background:transparent;color:#EAF0F8}
.p{background:radial-gradient(520px 260px at 0 0,rgba(59,124,255,.24),transparent 70%),#0F1B36;border:1px solid #2B4A82;border-radius:8px;padding:26px 28px 24px;overflow:hidden}
.v{display:flex;gap:18px;align-items:center}.ic{width:52px;height:52px;border-radius:12px;display:grid;place-items:center;flex:none}
.bad .ic{background:#E5484D}.warn .ic{background:#D98A12}.ok .ic{background:#1E8E5A}
h1{font-size:25px;font-weight:600;line-height:1.15;letter-spacing:-.02em}.v p{color:#B9C6D8;font-size:15px;margin-top:5px;line-height:1.4}
.t{margin-top:24px}.th{display:flex;justify-content:space-between;gap:14px;font-size:13px;color:#B9C6D8;margin-bottom:8px}.th b{color:#fff;font-weight:600}
.th span:first-child{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.w{display:flex;gap:14px;align-items:center}button{width:42px;height:42px;border-radius:3px;border:0;background:#DDE3EA;cursor:pointer;display:grid;place-items:center;flex:none}
button:hover{background:#fff}button:focus-visible{outline:3px solid #fff}canvas{width:100%;height:84px;cursor:pointer;display:block}
.l{display:flex;gap:18px;font-size:12px;color:#B9C6D8;margin-top:14px;flex-wrap:wrap}.l i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:6px;vertical-align:-1px}
.ms{display:grid;grid-template-columns:1fr 1fr;gap:32px;margin-top:24px;padding-top:20px;border-top:1px solid rgba(255,255,255,.12)}
.mt{display:flex;justify-content:space-between;font-size:13px;color:#B9C6D8;margin-bottom:12px}.mt b{color:#fff;font-size:15px}
.bar{position:relative;height:6px}.bar i{position:absolute;top:0;bottom:0}
.bar u{position:absolute;top:-6px;width:3px;height:18px;margin-left:-1px;background:#fff;box-shadow:0 0 0 2px #0F1B36}
.ends{display:flex;justify-content:space-between;font-size:11.5px;color:#93A4BA;margin-top:10px}
"""
JS = """
const col=q=>q>=.5?'#FF6B6B':q>=__GREY__?'#F2B84B':'#4CC2B4';
D.forEach((d,k)=>{const c=document.getElementById('c'+k),b=document.getElementById('b'+k),x=c.getContext('2d'),a=new Audio(d.a);
const play='<svg width="18" height="18" viewBox="0 0 24 24"><path d="M7 4v16l13-8z" fill="#08152A"/></svg>',stop='<svg width="18" height="18" viewBox="0 0 24 24"><path d="M6 4h4v16H6zM14 4h4v16h-4z" fill="#08152A"/></svg>';
function draw(){const r=window.devicePixelRatio||1,W=c.clientWidth,H=84;if(!W)return;c.width=W*r;c.height=H*r;x.scale(r,r);const n=d.h.length,s=W/n,p=a.currentTime/d.s;
for(let i=0;i<n;i++){const h=Math.max(3,d.h[i]*H);x.globalAlpha=a.currentTime>0&&i/n>p?.38:1;x.fillStyle=col(d.q[i]);x.beginPath();x.roundRect(i*s+s*.18,(H-h)/2,s*.64,h,2);x.fill()}
x.globalAlpha=1;if(a.currentTime>0){x.fillStyle='#fff';x.fillRect(p*W-1,0,2,H)}if(!a.paused)requestAnimationFrame(draw)}
b.innerHTML=play;b.onclick=()=>{if(a.paused){A.forEach(o=>o.pause());a.play();}else a.pause()};a.onplay=()=>{b.innerHTML=stop;draw()};a.onpause=()=>{b.innerHTML=play;draw()};a.onended=()=>{a.currentTime=0;draw()};
c.onclick=e=>{a.currentTime=e.offsetX/c.clientWidth*d.s;draw()};A.push(a);new ResizeObserver(draw).observe(c)});
"""
ICONS = {"bad": '<path d="M12 3 2 20h20L12 3Zm0 6v5m0 3v.5"/>', "warn": '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.3-1 .8-1 1.7m0 3v.3"/>', "ok": '<path d="m5 12.5 4.5 4.5L19 7.5"/>'}


def panel(tone, title, why, tracks: list[tuple[str, str, dict]], ai_score, similarity=None, caller=None, close=speaker.CLOSE) -> tuple[str, int]:
    """(HTML, height). tracks: [(heading, file name, track())]"""
    rows = "".join(f'<div class="t"><div class="th"><span><b>{escape(h)}</b> &nbsp;{escape(n)}</span><span>{t["s"]:.1f} s</span></div><div class="w"><button id="b{k}" aria-label="Play {escape(h)}"></button><div style="flex:1;min-width:0">'
                   f'<canvas id="c{k}"></canvas></div></div></div>' for k, (h, n, t) in enumerate(tracks))
    meters = meter("Signs of AI", ai_score, f"{ai_score * 100:.0f} / 100", [(voice.SURE, "#4CC2B4"), (.5, "#F2B84B"), (1, "#FF6B6B")], "Sounds human", "Sounds AI-made")
    if similarity is not None:
        meters += meter("Like the real person?" if caller is not None else "Same person?", max(similarity, 0), f"{max(similarity, 0) * 100:.0f} / 100", [(speaker.DIFFERENT, "#6C7F99"), (close, "#F2B84B"), (1, "#8AB4FF")], "Different person", "Same voice")
    if caller is not None:
        meters += meter("Like the suspected caller?", max(caller, 0), f"{max(caller, 0) * 100:.0f} / 100", [(speaker.DIFFERENT, "#6C7F99"), (speaker.SAME, "#F2B84B"), (1, "#8AB4FF")], "Different person", "Same voice")
    data = json.dumps([t for *_, t in tracks]).replace("</", "<\\/")
    html = (f'<!DOCTYPE html><html><head><meta charset="utf-8"><style>{CSS}</style></head><body><div class="p {tone}"><div class="v"><div class="ic"><svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.2" '
            f'stroke-linecap="round" stroke-linejoin="round">{ICONS[tone]}</svg></div><div><h1>{escape(title)}</h1><p>{escape(why)}</p></div></div>{rows}'
            f'<div class="l"><span><i style="background:#FF6B6B"></i>Sounds AI-made</span><span><i style="background:#F2B84B"></i>Unclear</span><span><i style="background:#4CC2B4"></i>Sounds human</span></div>'
            f'<div class="ms">{meters}</div></div><script>const A=[],D={data};{JS.replace("__GREY__", str(voice.SURE))}</script></body></html>')
    return html, 252 + 134 * len(tracks) + (90 if caller is not None else 0)
