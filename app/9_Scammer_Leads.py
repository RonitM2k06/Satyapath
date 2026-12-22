"""Scammer leads: cases that share phone numbers, UPI IDs, accounts, files or wording, and what to request from banks and telecom companies."""
import csv
import io
import sys
from html import escape
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import streamlit as st

import auth
import components as C
import ui
from core import leads
from db import store

c, case, officer = ui.page("Scammer leads", "Phone numbers, UPI IDs, accounts and messages that turn up in more than one case")
ui.require_case(case)

ICON = {"phone": "call", "UPI": "account_balance_wallet", "account": "account_balance"}
r = leads.analyse(c)
name = lambda i: f"#{i} · {r['cases'][i].title}"  # noqa: E731


def open_case(cid, fid=None):
    st.session_state["case_id"] = cid
    if fid:
        st.session_state["file_id"] = fid
        st.session_state["page"] = 1
    ui.go("3_Review.py" if fid else "2_Triage.py")


def link_map(group):
    """Cases on the left, shared identifiers on the right, a line for every case in which an identifier appears."""
    cut = lambda s, n: s if len(s) <= n else s[:n - 1] + "…"  # noqa: E731
    ls = [l for l in r["leads"] if len(set(l.places) & set(group)) > 1][:10]
    words = [x for x in r["links"] if x.wording and x.a in group and x.b in group]
    nodes = [(l.kind, l.value, [i for i in l.places if i in group]) for l in ls] + [("chat", "Same wording", [x.a, x.b]) for x in words]
    H = 58
    h = max(len(group), len(nodes)) * H + 10
    y = lambda i, n: (h - n * H) / 2 + i * H + H / 2  # noqa: E731
    pos, out = {cid: y(i, len(group)) for i, cid in enumerate(group)}, []
    for j, (kind, _, ids) in enumerate(nodes):
        for cid in ids:
            a, b = pos[cid], y(j, len(nodes))
            out.append(f'<path d="M290 {a} C400 {a} 430 {b} 540 {b}" fill="none" stroke="{"var(--ink-500)" if kind == "chat" else "var(--accent)"}" stroke-width="2" {"stroke-dasharray=\'5 5\'" if kind == "chat" else ""}/>')
    for cid in group:
        here = cid == case.case_id
        out.append(f'<rect x="4" y="{pos[cid] - 21}" width="286" height="42" rx="10" fill="var(--navy-700)" stroke="{"var(--accent)" if here else "none"}" stroke-width="3"/>'
                   f'<text x="18" y="{pos[cid] + 5}" font-size="13.5" font-weight="600" fill="#fff">{escape(cut(name(cid), 36))}</text>')
    label = {"phone": "Phone", "UPI": "UPI ID", "account": "Account", "chat": "Messages"}
    for j, (kind, value, _) in enumerate(nodes):
        b = y(j, len(nodes))
        out.append(f'<rect x="540" y="{b - 21}" width="296" height="42" rx="10" fill="var(--white)" stroke="{"var(--ink-500)" if kind == "chat" else "var(--accent)"}" stroke-width="1.5"/>'
                   f'<text x="554" y="{b - 3}" font-size="11" fill="var(--ink-500)">{label[kind]}</text><text x="554" y="{b + 13}" font-size="13.5" font-weight="600" fill="var(--ink-900)">{escape(cut(value, 36))}</text>')
    return f'<svg viewBox="0 0 840 {h}" style="width:100%;max-width:900px" role="img" aria-label="Map of linked cases">{"".join(out)}</svg>'


C.stat_strip([C.stat_tile("Linked groups", len(r["groups"]), "hub", "bad" if r["groups"] else "ok"),
              C.stat_tile("Cases in them", sum(map(len, r["groups"])), "folder_open", "navy", f"of {len(r['cases']) - len(r['copies'])} cases"),
              C.stat_tile("Shared identifiers", len(r["leads"]), "fingerprint", "accent", "phone, UPI ID or account")])
st.info("**These are leads, not proof.** A number or account can belong to a victim, or to someone whose account was misused. The bank's or telecom company's official reply shows who holds it.", icon=":material/info:")
if r["copies"]:
    st.caption(f"{len(r['copies'])} older case(s) hold the same files as a newer one and are left out: " + ", ".join(name(i) for i in sorted(r["copies"])))

if not r["groups"]:
    C.empty_state("link_off", "No linked cases", "No phone number, UPI ID, account, file or message is shared between the cases on this computer. Cases analysed before today need to be analysed again for message comparison.")

for n, g in enumerate(sorted(r["groups"], key=lambda g: (case.case_id not in g, -len(g)))):
    C.section(f"Group {n + 1}: {len(g)} cases may be connected", "includes the active case" if case.case_id in g else "")
    with C.card():
        st.markdown(link_map(g), unsafe_allow_html=True)
        cols = st.columns(min(len(g), 4))
        for j, cid in enumerate(g):
            if cols[j % len(cols)].button(f"Open case #{cid}", key=f"case{n}_{cid}", icon=":material/folder_open:", width="stretch"):
                open_case(cid)
    with st.expander("Why are these linked?", expanded=n == 0):
        for x in (x for x in r["links"] if x.a in g):
            st.markdown(f'<div style="font-weight:650;margin-top:6px">{escape(name(x.a))} and {escape(name(x.b))} '
                        f'<span class="sp-badge {"bad" if x.strong else "warn"}"><i></i>{"Shared identifier" if x.strong else "Similar wording only"}</span></div>'
                        + "".join(f'<div class="sp-caption">• {escape(t)}</div>' for t in leads.describe(x)), unsafe_allow_html=True)
            for la, lb in x.wording[:4]:
                st.markdown(f'<div style="margin:4px 0 4px 14px"><span class="sp-ent">{escape(la)}</span><span class="sp-ent">{escape(lb)}</span></div>', unsafe_allow_html=True)

if r["leads"]:
    C.section("Whose details to request first", "identifiers in the most cases come first")
    for n, l in enumerate(r["leads"][:30]):
        to, what = leads.ASK[l.kind]
        with C.card():
            a, b = st.columns([4.4, 1.9], vertical_alignment="center")
            a.markdown(f'<div class="sp-caption">{C.ms(ICON[l.kind])} {leads.KINDS[l.kind]}</div><div style="font-weight:700;font-size:16px">{escape(l.value)} <span class="sp-badge bad"><i></i>{len(l.places)} cases</span></div>'
                       f'<div style="margin-top:6px"><b>Ask:</b> {to}. {what}.</div>'
                       + "".join(f'<div class="sp-caption">{escape(name(i))}: {escape(", ".join(p[0] for p in l.places[i][:5]))}</div>' for i in l.cases), unsafe_allow_html=True)
            i, fid = next(((i, f) for i in l.cases for _, f in l.places[i] if f), (l.cases[0], None))
            if b.button("Open a file", key=f"lf{n}", icon=":material/open_in_new:", width="stretch"):
                open_case(i, fid)
            if auth.can("upload") and b.button("Not a suspect's", key=f"cl{n}", icon=":material/person_off:", width="stretch", help="For example the victim's own number. It is then ignored when cases are linked."):
                store.clear_identifier(c, l.kind, l.value, officer)
                st.rerun()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Type", "Identifier", "Cases", "Ask", "Details to request", "Status"])
    w.writerows([leads.KINDS[l.kind], "'" + l.value, "; ".join(name(i) for i in l.cases), leads.ASK[l.kind][0], leads.ASK[l.kind][1], "Lead, not verified"] for l in r["leads"])
    st.download_button("Download the request list", buf.getvalue().encode("utf-8-sig"), "scammer_leads.csv", "text/csv", icon=":material/download:")

C.section("Check a suspicious message", "nothing you paste is saved")
with C.card():
    msg = st.text_area("Paste an SMS, WhatsApp message or email", key="lead_msg", height=110, placeholder="Your KYC has expired. Pay Rs 500 to verify@okbank or call 90000 00000…")
    if st.button("Find leads", key="lead_go", type="primary", icon=":material/travel_explore:") and msg.strip():
        t = leads.from_text(c, msg)
        if not (t["found"] or t["urls"] or t["phrases"]):
            st.info("No phone number, UPI ID, account, link or typical scam wording was found.", icon=":material/info:")
        rows = [(leads.KINDS[k], v, "bad" if cs else "none", ("Already in " + ", ".join(f"case #{i}" for i in cs)) if cs else "New: not in any case here") for k, v, cs in t["found"]]
        rows += [("Link, do not open", u, "warn" if w else "none", w or "Check who owns the site") for u, w in t["urls"]]
        rows += [("Typical scam wording", f"“{p}”", "warn", "Often used in fraud messages") for p in t["phrases"]]
        st.markdown('<table class="sp-act">' + "".join(f'<tr><td><div class="sp-fsub">{escape(k)}</div><b style="word-break:break-all">{escape(v)}</b></td><td style="text-align:right"><span class="sp-badge {tone}"><i></i>{escape(n)}</span></td></tr>' for k, v, tone, n in rows) + "</table>", unsafe_allow_html=True)

if r["cleared"]:
    with st.expander(f"Marked as not a suspect's ({len(r['cleared'])})"):
        for n, k in enumerate(r["cleared"]):
            a, b = st.columns([4.4, 1.4], vertical_alignment="center")
            a.markdown(f'<b>{escape(k["value"])}</b> <span class="sp-caption">{leads.KINDS[k["kind"]]} · by {escape(k["marked_by"])}, {C.fmt_dt(k["marked_at"])}</span>', unsafe_allow_html=True)
            if auth.can("upload") and b.button("Undo", key=f"un{n}", icon=":material/undo:", width="stretch"):
                store.unclear_identifier(c, k["kind"], k["value"])
                st.rerun()
