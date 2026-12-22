"""Voice check: is this recording AI-made or a clone of a person? Verdict, playable waveforms, meters, next steps and a PDF for the lab. Experimental."""
import hashlib
import sys
from html import escape
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import streamlit as st

import auth
import components as C
import ui
import voice_view as V
from core import speaker, voice
from core.voice_report import voice_report_pdf

c, case, officer = ui.page("Voice check", "Find AI-made and cloned voices in calls and voice notes")
ui.require_case(case)
if not voice.available():
    C.empty_state("mic", "Voice detector not installed", "Put spectra-0.onnx into models/voice.")
    st.stop()
if not auth.can("upload"):
    ui.read_only_notice()

st.markdown("""<style>
.st-key-voice_up [data-testid="stFileUploader"] section, .st-key-voice_up [data-testid="stFileUploaderDropzone"] { min-height: 92px !important; padding: 14px !important; }
.st-key-voice_up [data-testid="stFileUploaderDropzone"] > div:not(:has(button)):not(:has([data-testid="stFileUploaderFile"])), .st-key-voice_up [data-testid="stFileUploaderDropzoneInstructions"] { display: none !important; }
</style>""", unsafe_allow_html=True)
with C.card(key="voice_up"):
    a, b = st.columns(2)
    up = a.file_uploader("1. Suspicious recording", type=voice.TYPES, key="v_sus", disabled=not auth.can("upload"))
    ref = b.file_uploader("2. Genuine recording of the person (to find a clone)", type=voice.TYPES, key="v_ref", disabled=not auth.can("upload") or not speaker.available())
    st.markdown('<div class="sp-caption">WhatsApp voice notes, call recordings and videos: OGG, MP3, M4A, WAV, MP4 and others. At least 3 seconds of clear speech works best.</div>', unsafe_allow_html=True)
    hin = st.radio("Language spoken", ["Hindi or English", "Another language"], horizontal=True, key="v_lang") == "Hindi or English"

if not up:
    how = [("graphic_eq", "Listens for AI", "Software leaves small traces in a voice that people rarely hear."), ("record_voice_over", "Compares the voices", "Does it sound like the real person?"),
           ("fact_check", "Gives one answer", "AI-made and the same voice together point to a clone.")]
    for col, (icon, t, d) in zip(st.columns(3), how):
        with col, C.card():
            st.markdown(f'<div style="width:46px;height:46px;border-radius:12px;background:var(--accent-50);color:var(--accent-600);display:grid;place-items:center">{C.ms(icon)}</div>'
                        f'<div style="font-weight:700;font-size:16px;margin-top:12px">{t}</div><div class="sp-caption" style="font-size:13px;margin:4px 0 12px">{d}</div>', unsafe_allow_html=True)
    st.stop()


@st.cache_data(show_spinner=False, max_entries=20)
def listen(data: bytes, hindi: bool, cutoff: float):      # cutoff: so that a new calibration is not hidden by the cache
    r = voice.check(data, hindi_english=hindi)
    return r, V.track(voice.load(data), r) if r["level"] else None


@st.cache_data(show_spinner=False, max_entries=20)
def match(x: bytes, y: bytes):
    return speaker.compare(x, y)


data, refd = up.getvalue(), ref.getvalue() if ref else None
r2 = t2 = same = None
try:
    with st.spinner("Listening on this computer…"):
        r, t = listen(data, hin, voice.threshold(hin))
        if refd and refd != data and r["level"]:
            r2, t2 = listen(refd, hin, voice.threshold(hin))
            same = match(data, refd) if r2["level"] else None
except voice.VoiceError as e:
    st.error(str(e), icon=":material/error:")
    st.stop()
except Exception as e:  # noqa: BLE001
    st.error(f"The check could not run ({type(e).__name__}). Try another copy of the recording.", icon=":material/error:")
    st.stop()
if not r["level"]:
    C.empty_state("volume_off", "No clear sound", "The recording is silent or too quiet to check.")
    st.stop()
if refd == data:
    st.warning("Both uploads are the same file. Choose a different, known genuine recording.", icon=":material/warning:")
elif refd and not same:
    st.warning("The genuine recording is silent or too quiet to compare.", icon=":material/warning:")

if same:
    tone, title, why = speaker.conclude(r["level"], same["level"])
    tone = "ok" if tone == "none" else tone
else:
    tone, title, why = V.VERDICTS[r["level"]]
sim = same["similarity"] if same else None
html, height = V.panel(tone, title, why, [("Suspicious", up.name, t)] + ([("Genuine", ref.name, t2)] if same else []), r["score"], sim)
st.iframe(html, height=height)
if r2 and r2["level"] == "ai":
    st.warning("The recording given as genuine also sounds AI-made. Check where it came from.", icon=":material/warning:")

GOOD, WARN, BAD = ("ok", "check_circle"), ("warn", "error"), ("bad", "warning")
checks = [({"ai": BAD, "none": GOOD}.get(r["level"], WARN), "Traces of AI", {"ai": "Found", "none": "None found"}.get(r["level"], "Not clear"), f"{sum(q >= .5 for _, q in r['parts'])} of {len(r['parts'])} parts sound AI-made")]
if same:
    checks.append(({"same": GOOD, "different": WARN}.get(same["level"], WARN), "Same person", {"same": "Sounds the same", "different": "Sounds different"}.get(same["level"], "Not clear"), "Compared with the genuine recording"))
else:
    checks.append((("none", "person_add"), "Same person", "Not checked", "Add a genuine recording to find a clone"))
clear = r["clarity"] >= voice.NOISY_DB
checks.append((GOOD if clear else WARN, "Recording quality", "Clear enough" if clear else "Noisy", f"{r['seconds']:.0f} seconds" + ("" if clear else ". Noise can hide a clone")))
for col, ((tn, icon), name, value, note) in zip(st.columns(3), checks):
    with col, C.card():
        st.markdown(f'<div class="sp-caption" style="font-size:13px">{name}</div><div style="font-weight:700;font-size:18px;margin:4px 0;color:var(--ink-900)"><span style="color:var(--{tn})">{C.ms(icon)}</span> {value}</div>'
                    f'<div class="sp-caption" style="padding-bottom:10px">{note}</div>', unsafe_allow_html=True)

l, s = st.columns([2.2, 1])
with l, C.card():
    st.markdown('<div style="font-weight:700;font-size:16px;margin-bottom:6px">What to do next</div>' + "".join(
        f'<div style="display:flex;gap:10px;margin:8px 0"><span style="width:22px;height:22px;border-radius:50%;background:var(--navy-700);color:#fff;display:grid;place-items:center;font-size:12px;font-weight:700;flex:none">{i}</span><span>{escape(x)}</span></div>'
        for i, x in enumerate(V.STEPS[tone], 1)) + '<div style="height:8px"></div>', unsafe_allow_html=True)
with s, C.card():
    st.markdown('<div style="font-weight:700;font-size:16px">For the forensic lab</div><div class="sp-caption" style="margin:4px 0 8px">Result, measurements, file fingerprints and limits on one page.</div>', unsafe_allow_html=True)
    files = [dict(role="Suspicious recording", name=up.name, sha=hashlib.sha256(data).hexdigest(), track=t)] + ([dict(role="Genuine recording", name=ref.name, sha=hashlib.sha256(refd).hexdigest(), track=t2)] if same else [])
    st.download_button("Download report", voice_report_pdf(f"#{case.case_id} {case.title}", officer, "Hindi or English" if hin else "Another language", title, why, files, r, sim),
                       f"voice_check_case_{case.case_id}.pdf", "application/pdf", icon=":material/picture_as_pdf:", type="primary", width="stretch")
with st.expander("How reliable is this?"):
    st.markdown("""**Experimental. It never changes a file's score or verdict, and the recordings are not saved in the case.**

- **Hindi test clips:** all 40 clones were caught and none of 60 real people was flagged. These clones came from two older tools.
- **Loud noise:** it caught only half of the clones. It then says "Too noisy" instead of "No sign".
- **Tamil, Assamese and Nepali:** it wrongly flags many real voices.
- **Same person:** 97% recognised, 0.2% of different people mixed up, on 61 Hindi speakers. Recordings from different days score lower.

It uses two public models: Spectra-0 by lab260 (non-commercial use) and WeSpeaker (CC BY 4.0).""")
