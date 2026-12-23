"""Case assistant: a chat about the whole case. Fixed rules over the stored results, no language model, works offline."""
import json
import re
import sys
from html import escape
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import streamlit as st

import components as C
import ui
from core import assistant
from db import store

c, case, officer = ui.page("Case assistant", "Ask about this case in plain words. Every answer comes from the stored evidence")
ui.require_case(case)
cid = case.case_id
key = f"chat_{cid}"
chat = st.session_state.setdefault(key, [])
names = {f.file_id: f.original_name for f in store.list_files(c, cid)}


def show(text: str) -> str:
    """The answer as HTML: bullets, numbered steps, file names and amounts stand out."""
    out = []
    for ln in text.split("\n"):
        h = escape(ln)
        for n in sorted(names.values(), key=len, reverse=True):
            h = re.sub(r"(?<![\w.>])" + re.escape(escape(n)) + r"(?![\w<])", f"<b>{escape(n)}</b>", h)
        h = re.sub(r"(₹[\d,]+(?:\.\d+)?)", r'<b class="am">\1</b>', h)
        m = re.match(r"(- |\d+\. )(.*)", h)
        out.append(f'<div class="li"><i>{"•" if m.group(1) == "- " else m.group(1).strip()}</i><span>{m.group(2)}</span></div>' if m else f'<div class="ln">{h}</div>')
    return "".join(out)


def ask(q: str) -> None:
    try:
        text, fids = assistant.answer_case(c, cid, q, next((x[2] for x in reversed(chat) if x[2]), None), next((x[2] for x in reversed(chat) if len(x[2]) > 1), None))
    except Exception as e:  # noqa: BLE001 - never show a traceback to the officer
        text, fids = f"That question could not be answered ({type(e).__name__}). Try one of the questions on the right.", []
    chat.append((q, text, fids))


typed = st.chat_input("Ask about this case, in English or Hindi. Try “find” and a number, name or word")
left, right = st.columns([2.3, 1], gap="large")
with right:
    C.section("Try asking")
    for i, q in enumerate(assistant.CASE_QUESTIONS):
        if st.button(q, key=f"cq{i}", width="stretch"):
            typed = q
    if chat or typed:
        if st.button("Clear the chat", key="cclear", icon=":material/restart_alt:", width="stretch"):
            st.session_state[key] = []
            st.rerun()
    st.markdown('<div class="sp-caption" style="margin-top:8px">Rule-based and offline. It repeats what the evidence says and never guesses. The chat is not saved.</div>', unsafe_allow_html=True)
if typed:
    ask(typed)
with left:
    if not chat:
        C.empty_state("forum", "Ask me about this case", "For example: which file should I open first? Do the payments match the bank? Or find a phone number across all the evidence.")
    for n, (q, text, fids) in enumerate(chat):
        st.markdown(f'<div class="sp-me"><span>{escape(q)}</span></div><div class="sp-bot"><div class="sp-ic s">{C.ms("forum")}</div><div>{show(text)}</div></div>', unsafe_allow_html=True)
        fids = [i for i in fids if i in names][:3]
        if fids:
            for col, i in zip(st.columns(3), fids):
                if col.button(names[i], key=f"cf{n}_{i}", icon=":material/open_in_new:", width="stretch"):
                    st.session_state["file_id"] = i
                    ui.go("3_Review.py")
    if chat:
        for col, q in zip(st.columns(3), assistant.suggest(c, cid, chat[-1][2], [x[0] for x in chat])):
            if col.button(q, key=f"next{len(chat)}_{q}", icon=":material/subdirectory_arrow_right:", width="stretch"):
                ask(q)
                st.rerun()
        words = json.dumps(chat[-1][1].replace("₹", "rupees ").replace("\n", ". ")).replace("<", "\\u003c")
        st.iframe(f"""<!DOCTYPE html><html><body style="margin:0;background:transparent"><button id="b" style="font:500 14px 'IBM Plex Sans','Segoe UI',sans-serif;color:#DDE3EA;background:#101C36;border:1px solid #2A416D;border-radius:6px;padding:9px 14px;cursor:pointer">Read the last answer aloud</button>
<script>const t={words},b=document.getElementById('b'),s=window.speechSynthesis;if(!s)b.style.display='none';b.onclick=()=>{{if(s.speaking){{s.cancel();b.textContent='Read the last answer aloud';return}}const u=new SpeechSynthesisUtterance(t);u.lang='en-IN';u.onend=()=>b.textContent='Read the last answer aloud';b.textContent='Stop reading';s.speak(u)}}</script></body></html>""", height=46)
