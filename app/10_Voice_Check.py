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

c, case, officer = ui.page("Voice check", "Find AI-made, cloned and imitated voices in calls and voice notes")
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
    a, b, d3 = st.columns(3)
    up = a.file_uploader("1. Suspicious recording", type=voice.TYPES, key="v_sus", disabled=not auth.can("upload"))
    refs = b.file_uploader("2. The real person: 1 to 3 recordings", type=voice.TYPES, accept_multiple_files=True, key="v_ref", disabled=not auth.can("upload") or not speaker.available())
    call = d3.file_uploader("3. The suspected caller, speaking normally (optional)", type=voice.TYPES, key="v_call", disabled=not auth.can("upload") or not speaker.available())
    st.markdown('<div class="sp-caption">WhatsApp voice notes, call recordings and videos: OGG, MP3, M4A, WAV, MP4 and others. At least 3 seconds of clear speech; 10 or more is better. For the real person, <b>two or three recordings from different days are more reliable than one</b>. Use normal speech such as an interview or a call, not acting or film dialogues.</div>', unsafe_allow_html=True)
    hin = st.radio("Language spoken", ["Hindi or English", "Another language"], horizontal=True, key="v_lang") == "Hindi or English"

if not up:
    how = [("graphic_eq", "Listens for AI", "Software leaves small traces in a voice that people rarely hear."), ("record_voice_over", "Compares the voices", "Is it the real person, or someone imitating them?"),
           ("fact_check", "Gives one answer", "AI and the same voice: a clone. Human and another voice: possible mimicry.")]
    for col, (icon, t, d) in zip(st.columns(3), how):
        with col, C.card():
            st.markdown(f'<div class="sp-ic s">{C.ms(icon)}</div>'
                        f'<div style="font-weight:700;font-size:16px;margin-top:12px">{t}</div><div class="sp-caption" style="font-size:13px;margin:4px 0 12px">{d}</div>', unsafe_allow_html=True)
    st.stop()


@st.cache_data(show_spinner=False, max_entries=20)
def listen(data: bytes, hindi: bool, cutoff: float):      # cutoff: so that a new calibration is not hidden by the cache
    r = voice.check(data, hindi_english=hindi)
    return r, V.track(voice.load(data), r) if r["level"] else None


@st.cache_data(show_spinner=False, max_entries=20)
def match(x: bytes, *y: bytes):
    return speaker.compare(x, *y)


data = up.getvalue()
refs = list(refs or [])[:3]
clean = list({f.getvalue(): f for f in refs if f.getvalue() != data}.values())      # no copy twice, and not the questioned recording itself
ref = clean[0] if clean else refs[0] if refs else None
refd = ref.getvalue() if ref else None
more = []
calld = call.getvalue() if call else None
other = t3 = None
r2 = t2 = same = changed = None
try:
    with st.spinner("Listening on this computer…"):
        r, t = listen(data, hin, voice.threshold(hin))
        if refd and refd != data and r["level"]:
            r2, t2 = listen(refd, hin, voice.threshold(hin))
            for f in clean[1:]:
                rx, tx = listen(f.getvalue(), hin, voice.threshold(hin))
                if rx["level"]:
                    more.append((f, rx, tx))
            same = match(data, refd, *[f.getvalue() for f, *_ in more]) if r2["level"] else None
            if same:
                r, changed = speaker.with_reference(r, r2)
                if calld and calld not in (data, *[f.getvalue() for f in clean]):
                    r3, t3 = listen(calld, hin, voice.threshold(hin))
                    other = match(data, calld) if r3["level"] else None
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
    if changed:
        why = f"{why} {changed}" if r["level"] == "ai" else changed
    if other:
        tone, title, why = speaker.with_caller(r["level"], same["similarity"], other["similarity"])
        tone = "ok" if tone == "none" else tone
        if r["level"] in ("noisy", "unclear"):
            why += " The AI check could not decide" + (", because of background noise." if r["level"] == "noisy" else ".")
else:
    tone, title, why = V.VERDICTS[r["level"]]
sim = same["similarity"] if same else None
html, height = V.panel(tone, title, why, [("Suspicious", up.name, t)] + ([("Real person", ref.name, t2)] + [("Real person", f.name, tx) for f, _, tx in more] if same else []) + ([("Suspected caller", call.name, t3)] if other else []), r["score"], sim, other["similarity"] if other else None, close=same["close"] if same else speaker.CLOSE)
st.iframe(html, height=height)
if calld and not refd:
    st.info("Add the real person's recording (2) as well. The suspected caller is compared against it.", icon=":material/info:")
if (r2 and r2["level"] == "ai") or any(rx["level"] == "ai" for _, rx, _ in more):
    st.warning("The recording given as genuine also sounds AI-made. Check where it came from.", icon=":material/warning:")

GOOD, WARN, BAD = ("ok", "check_circle"), ("warn", "error"), ("bad", "warning")
checks = [({"ai": BAD, "none": GOOD}.get(r["level"], WARN), "Traces of AI", {"ai": "Found" if not changed else "Likely", "none": "None found"}.get(r["level"], "Not clear"), f"{sum(q >= .5 for _, q in r['parts'])} of {len(r['parts'])} parts sound AI-made")]
if same:
    checks.append(({"same": GOOD, "different": WARN}.get(same["level"], WARN), "Same person", {"same": "Sounds the same", "different": "Sounds different"}.get(same["level"], "Not a close match"), "Compared with the genuine recording" if same["used"] == 1 else f"Compared with {same['used']} genuine recordings"))
else:
    checks.append((("none", "person_add"), "Same person", "Not checked", "Add a genuine recording to find a clone"))
clear = r["clarity"] >= voice.NOISY_DB
checks.append((GOOD if clear else WARN, "Recording quality", "Clear enough" if clear else "Noisy", f"{r['seconds']:.0f} seconds" + ("" if clear else ". Noise can hide a clone")))
for col, ((tn, icon), name, value, note) in zip(st.columns(3), checks):
    with col, C.card():
        st.markdown(f'<div class="sp-caption" style="font-size:13px">{name}</div><div style="font-weight:700;font-size:18px;margin:4px 0;color:var(--ink-900)"><span style="color:var(--{tn})">{C.ms(icon)}</span> {value}</div>'
                    f'<div class="sp-caption" style="padding-bottom:10px">{note}</div>', unsafe_allow_html=True)

rows, reason = speaker.explain(r, title, sim, other["similarity"] if other else None, changed, same["close"] if same else speaker.CLOSE)
TINT = {"AI-made": "bad", "AI in most parts": "bad", "AI in some parts": "warn", "Different person": "warn", "Closer to the suspected caller": "bad", "Undecided": "warn", "Unclear": "warn", "Partly similar": "warn", "Too close to tell": "warn", "Noisy: less reliable": "warn", "Short: less reliable": "warn"}
with C.card():
    st.markdown('<div style="font-weight:700;font-size:16px;margin-bottom:4px">Why this result</div>'
                f'<div style="margin-bottom:10px">{escape(reason)}</div><table style="width:100%;border-collapse:collapse;font-size:14px">'
                '<tr style="text-align:left;color:var(--ink-500)"><th style="padding:7px 8px 7px 0;font-weight:600">What was measured</th><th style="padding:7px 8px;font-weight:600">Result</th><th style="padding:7px 8px;font-weight:600">Limit</th><th style="padding:7px 0 7px 8px;font-weight:600">What it says</th></tr>'
                + "".join(f'<tr style="border-top:1px solid var(--ink-100)"><td style="padding:8px 8px 8px 0">{escape(x["Parameter"])}</td><td style="padding:8px;font-weight:700">{escape(x["Measured"])}</td>'
                          f'<td style="padding:8px;color:var(--ink-500)">{escape(x["Limit"])}</td><td style="padding:8px 0 8px 8px"><span class="sp-badge {TINT.get(x["Says"], "ok")}"><i></i>{escape(x["Says"])}</span></td></tr>' for x in rows)
                + '</table><div style="height:10px"></div>', unsafe_allow_html=True)

l, s = st.columns([2.2, 1])
with l, C.card():
    st.markdown('<div style="font-weight:700;font-size:16px;margin-bottom:6px">What to do next</div>' + "".join(
        f'<div style="display:flex;gap:10px;margin:8px 0"><span style="width:22px;height:22px;border-radius:50%;background:var(--navy-700);color:#fff;display:grid;place-items:center;font-size:12px;font-weight:700;flex:none">{i}</span><span>{escape(x)}</span></div>'
        for i, x in enumerate(V.MIMIC_STEPS if "mimicry" in title.lower() else V.STEPS[tone], 1)) + '<div style="height:8px"></div>', unsafe_allow_html=True)
with s, C.card():
    st.markdown('<div style="font-weight:700;font-size:16px">For the forensic lab</div><div class="sp-caption" style="margin:4px 0 8px">Result, measurements, file fingerprints and limits on one page.</div>', unsafe_allow_html=True)
    files = ([dict(role="Suspicious recording", name=up.name, sha=hashlib.sha256(data).hexdigest(), track=t)] + ([dict(role="Real person", name=ref.name, sha=hashlib.sha256(refd).hexdigest(), track=t2)] + [dict(role=f"Real person, recording {k}", name=f.name, sha=hashlib.sha256(f.getvalue()).hexdigest(), track=tx) for k, (f, _, tx) in enumerate(more, 2)] if same else [])
             + ([dict(role="Suspected caller", name=call.name, sha=hashlib.sha256(calld).hexdigest(), track=t3)] if other else []))
    st.download_button("Download report", voice_report_pdf(f"#{case.case_id} {case.title}", officer, "Hindi or English" if hin else "Another language", title, why, files, r, sim, other["similarity"] if other else None, close=same["close"] if same else speaker.CLOSE),
                       f"voice_check_case_{case.case_id}.pdf", "application/pdf", icon=":material/picture_as_pdf:", type="primary", width="stretch")
with st.expander("How reliable is this?"):
    st.markdown("""**Experimental. It never changes a file's score or verdict, and the recordings are not saved in the case.**

- **Hindi test clips:** all 40 clones were caught and none of 60 real people was flagged. These clones came from two older tools.
- **Loud noise** (tested with background chatter): noise hides most clones, so it usually says "Too noisy". A genuine recording made in the same place helps: it then caught about 4 in 10 of the hidden clones without flagging a real voice.
- **Mimicry by a person:** a practised mimic of an actor reached 52 out of 100 against the actor, so only 60 or more counts as a close match, or 65 when two or three genuine recordings are given. That is one mimic, not a measured success rate. With real people in different interviews (English, 15 people), 92% of the pairs reached 60, so some genuine recordings are also shown as "not a close match". A better mimic can still pass. In a small Hindi test on 23 Dec, all 5 mimicry clips of two actors were flagged, but so were 2 genuine film dialogues compared with an interview: acting changes the voice. Untrained imitators rarely fool this kind of check, but skilled ones sometimes do. Short clips and strong acting make it less reliable.
- **Tamil, Assamese and Nepali:** it wrongly flags many real voices.
- **Same person:** 97% recognised, 0.2% of different people mixed up, on 61 Hindi speakers. Recordings from different days score lower.

It uses two public models: Spectra-0 by lab260 (non-commercial use) and WeSpeaker (CC BY 4.0).""")
