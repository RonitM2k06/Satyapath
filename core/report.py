"""PDF reports (ReportLab): one file, or a whole case.

Contents: file hash, AI verdict (triage aid), page image with finding boxes (+ strongest heatmap), findings with the
officer's decisions, chain-of-custody log, limitations. Exporting writes a custody_log row (action "export").
Text is sanitised to Latin-1 because the built-in PDF fonts cannot draw Devanagari or the rupee sign.
"""
from __future__ import annotations

import io
import json
from datetime import datetime, timezone
from xml.sax.saxutils import escape

import cv2
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from core import crosscheck, render
from core.models import EvidenceFile, Finding
from db import store

NAVY, ORANGE = colors.HexColor("#0B1F3A"), colors.HexColor("#F28C28")
VERDICT_COL = {"Consistent": "#2E7D32", "Needs review": "#B26A00", "Strong signs of tampering": "#C62828"}
DISCLAIMER = "AI-assisted - the officer decides. This report is a triage aid, not a forensic ruling."
LIMITATIONS = [
    "Findings are statistical indicators; each one needs an officer's judgement against the original evidence.",
    "Detectors cannot see edits that leave no trace: a single final re-save at lower quality hides earlier JPEG history, "
    "resampled pastes and small text patches are often missed, and PDF text edits leave no pixel trace.",
    "Genuine seals, logos and low-quality screenshots can look unusual to the noise and compression detectors (false alarms).",
    "OCR can misread text, especially in Hindi or low-resolution images; verify extracted values by eye.",
    "Metadata (EXIF, PDF info) is easy to strip or forge: absence of metadata proves nothing, and clean metadata proves nothing.",
    "Developed and measured on synthetic data only (see eval/results.md); real-world accuracy is unknown.",
]
W = A4[0] - 30 * mm
_ss = getSampleStyleSheet()
H1 = ParagraphStyle("h1", parent=_ss["Title"], textColor=NAVY, fontSize=20, alignment=0, spaceAfter=4)
H2 = ParagraphStyle("h2", parent=_ss["Heading2"], textColor=NAVY, spaceBefore=10, spaceAfter=4, keepWithNext=1)
BODY = ParagraphStyle("b", parent=_ss["BodyText"], fontSize=9, leading=12)
SMALL = ParagraphStyle("s", parent=BODY, fontSize=7.5, leading=9.5)
MONO = ParagraphStyle("m", parent=BODY, fontName="Courier", fontSize=7.5, leading=9)


def _t(s) -> str:
    """Escape for Paragraph and force Latin-1 (unsupported characters become '?')."""
    return escape(str(s if s is not None else "").replace("\u20b9", "Rs ").encode("latin-1", "replace").decode("latin-1"))


def P(s, style=BODY):
    return Paragraph(_t(s), style)


def _img(rgb, max_w, max_h):
    ok, buf = cv2.imencode(".jpg", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 82])
    h, w = rgb.shape[:2]
    s = min(max_w / w, max_h / h)
    return Image(io.BytesIO(buf.tobytes()), width=w * s, height=h * s)


def _table(rows, widths, header=True):
    t = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
    st = [("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#B8C2D3")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
          ("FONTSIZE", (0, 0), (-1, -1), 8), ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]
    if header:
        st += [("BACKGROUND", (0, 0), (-1, 0), NAVY), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white)]
    t.setStyle(TableStyle(st))
    return t


def _footer(canvas, doc):
    canvas.saveState()
    canvas.setFillColor(NAVY)
    canvas.rect(0, A4[1] - 8 * mm, A4[0], 8 * mm, stroke=0, fill=1)
    canvas.setFillColor(ORANGE)
    canvas.rect(0, A4[1] - 8 * mm, 4 * mm, 8 * mm, stroke=0, fill=1)
    canvas.setFillColor(colors.white)
    canvas.setFont("Helvetica-Bold", 8)
    canvas.drawString(10 * mm, A4[1] - 5.5 * mm, "Satyapath - digital evidence triage")
    canvas.drawRightString(A4[0] - 10 * mm, A4[1] - 5.5 * mm, "AI-assisted - officer decides")
    canvas.setFillColor(colors.grey)
    canvas.setFont("Helvetica", 7)
    canvas.drawString(15 * mm, 8 * mm, f"Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC")
    canvas.drawRightString(A4[0] - 15 * mm, 8 * mm, f"Page {doc.page}")
    canvas.restoreState()


def _decision_for(findings: list[Finding], latest: dict) -> str:
    act = [f for f in findings if f.score > 0]
    if not act:
        return "No findings to review"
    n = {d: sum(1 for f in act if latest.get(f.finding_id) and latest[f.finding_id].decision == d) for d in ("accept", "reject", "correct")}
    pend = len(act) - sum(n.values())
    if pend == len(act):
        return "Pending: no finding reviewed yet"
    return f"{n['accept']} accepted, {n['reject']} rejected, {n['correct']} corrected, {pend} pending"


def _file_section(conn, f: EvidenceFile, heading_style=H2) -> list:
    r = store.get_result(conn, f.file_id)
    findings = store.list_findings(conn, f.file_id)
    reviews = store.list_reviews_for_file(conn, f.file_id)
    latest = {rv.finding_id: rv for rv in reviews}
    out = [Paragraph(_t(f"File: {f.original_name}"), heading_style)]
    out.append(_table([[P("SHA-256 at ingest"), Paragraph(_t(f.sha256), MONO)],
                       [P("Type / pages"), P(f"{f.mime} / {f.pages}")], [P("Ingested"), P(f.ingested_at)]], [35 * mm, W - 35 * mm], header=False))
    out.append(Spacer(1, 4))
    if r:
        col = VERDICT_COL.get(r.verdict, "#0B1F3A")
        out.append(Paragraph(f'<b>AI verdict:</b> <font color="{col}"><b>{_t(r.verdict)}</b></font> &nbsp; score {r.score:.0f}/100 &nbsp; '
                             f'confidence {_t(r.confidence)} &nbsp; (modules: ' + _t(", ".join(f"{m} {s:.2f}" for m, s in sorted(r.module_scores.items()))) + ")", BODY))
    else:
        out.append(P("Not analysed."))
    for x in crosscheck.conflicts(conn, f.case_id).get(f.file_id, []):
        state = {None: "not decided yet", "accept": f"confirmed by {x['officer']}", "reject": f"explained, marked by {x['officer']}"}[x["decision"]]
        out.append(Paragraph(f'<b>Contradicts other evidence:</b> {_t(x["title"])}. {_t(x["detail"])} <b>Officer:</b> {_t(state)}.', BODY))
    out.append(Paragraph(f"<b>Officer decision on the file's own findings:</b> {_t(_decision_for(findings, latest))}", BODY))
    out.append(Spacer(1, 4))
    shown = findings
    for page in range(1, max(f.pages, 1) + 1):
        if page > 3:
            out.append(P(f"({f.pages - 3} further page(s) not drawn)", SMALL))
            break
        try:
            heats = render.available_heatmaps(f, page)
            ims = [_img(render.render(f, page, None, shown), (W / (2 if heats else 1)) - 2, 110 * mm)]
            if heats:
                best = max((x for x in findings if x.module == "B" and x.page == page), key=lambda x: x.score, default=None)
                m = next((k for k, v in render.HEATMAP_METHODS.items() if best and k in heats and best.type.startswith(k.split("_")[0][:3])), heats[0])
                ims.append(_img(render.render(f, page, m, shown), W / 2 - 2, 110 * mm))
            cap = f"Page {page}: original with finding boxes" + (f" | {render.HEATMAP_METHODS[m]} overlay" if heats else "")
            out.append(KeepTogether([Table([ims], colWidths=[W / len(ims)] * len(ims)), P(cap, SMALL)]))
        except Exception as e:  # noqa: BLE001
            out.append(P(f"(page {page} image unavailable: {e})", SMALL))
    out.append(Paragraph("Findings and officer decisions", H2))
    if not findings:
        out.append(P("No findings were raised."))
    else:
        rows = [["#", "Mod", "Type", "Score", "Page / box", "Why", "Officer decision"]]
        for x in findings:
            rv = [v for v in reviews if v.finding_id == x.finding_id]
            dec = "; ".join(f"{v.decision} by {v.officer} ({v.timestamp[:16]})" + (f": {v.note}" if v.note else "") for v in rv) or ("(info)" if x.score == 0 else "pending")
            box = f"p{x.page} " + ("x={} y={} w={} h={}".format(*x.bbox) if x.bbox else "-")
            rows.append([P(x.finding_id, SMALL), P(x.module, SMALL), P(x.type, SMALL), P(f"{x.score:.2f}", SMALL), P(box, SMALL),
                         P(x.reason, SMALL), P(dec, SMALL)])
        out.append(_table(rows, [8 * mm, 9 * mm, 22 * mm, 11 * mm, 24 * mm, W - 124 * mm, 50 * mm]))
    out.append(Paragraph("Chain of custody", H2))
    rows = [["Time (UTC)", "Action", "Actor", "Details"]]
    for c in store.get_custody_log(conn, f.file_id):
        rows.append([P(c["timestamp"][:19], SMALL), P(c["action"], SMALL), P(c["actor"], SMALL), P((c["details"] or "")[:300], SMALL)])
    out.append(_table(rows, [32 * mm, 16 * mm, 24 * mm, W - 72 * mm]))
    return out


def result_text(r, items) -> str:
    return f"{crosscheck.CONTRADICTED} by other evidence (image checks: {r.verdict})" if crosscheck.standing(items) else r.verdict


def decision_text(findings, latest, items) -> str:
    """The officer's decisions on contradictions come before those on the file's own findings."""
    own = _decision_for(findings, latest)
    if not items:
        return own
    n = {k: sum(x["decision"] == k for x in items) for k in (None, "accept", "reject")}
    parts = [f"{n[k]} {w}" for k, w in ((None, "not decided"), ("accept", "confirmed"), ("reject", "explained")) if n[k]]
    return "Contradictions: " + ", ".join(parts) + ("" if own == "No findings to review" else f". Findings: {own}")


def _limitations() -> list:
    return [Paragraph("Limitations", H2)] + [Paragraph("- " + _t(s), BODY) for s in LIMITATIONS]


def _build(story, title) -> bytes:
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                      title=title, author="Satyapath").build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buf.getvalue()


def file_report_pdf(conn, file_id: int, officer: str) -> bytes:
    f = store.get_file(conn, file_id)
    case = store.get_case(conn, f.case_id)
    story = [Paragraph("Evidence file report", H1), P(DISCLAIMER),
             P(f"Case #{case.case_id}: {case.title} | Case officer: {case.officer_name} | Report prepared by: {officer or '-'}"), Spacer(1, 6)]
    story += _file_section(conn, f, H2) + _limitations()
    pdf = _build(story, f"Satyapath report - {f.original_name}")
    store.log_custody(conn, file_id, "export", officer or "unknown", json.dumps({"report": "file", "bytes": len(pdf)}))
    return pdf


def case_report_pdf(conn, case_id: int, officer: str) -> bytes:
    case = store.get_case(conn, case_id)
    files = store.list_files(conn, case_id)
    res = {f.file_id: store.get_result(conn, f.file_id) for f in files}
    clash = crosscheck.conflicts(conn, case_id)
    files = sorted(files, key=lambda f: (not crosscheck.standing(clash.get(f.file_id)), -(res[f.file_id].score if res[f.file_id] else -1)))
    story = [Paragraph("Case report", H1), P(DISCLAIMER),
             P(f"Case #{case.case_id}: {case.title} | Case officer: {case.officer_name} | Created {case.created_at} | Report prepared by: {officer or '-'}"),
             Spacer(1, 6), Paragraph("Summary (contradicted files first, then highest score)", H2)]
    rows = [["File", "Score", "Result", "Conf.", "SHA-256 (first 16)", "Officer decision"]]
    for f in files:
        r = res[f.file_id]
        fnds = store.list_findings(conn, f.file_id)
        latest = {rv.finding_id: rv for rv in store.list_reviews_for_file(conn, f.file_id)}
        rows.append([P(f.original_name, SMALL), P(f"{r.score:.0f}" if r else "-", SMALL), P(result_text(r, clash.get(f.file_id)) if r else "not analysed", SMALL),
                     P(r.confidence if r else "", SMALL), P(f.sha256[:16], SMALL), P(decision_text(fnds, latest, clash.get(f.file_id)), SMALL)])
    story.append(_table(rows, [42 * mm, 11 * mm, 34 * mm, 14 * mm, 32 * mm, W - 133 * mm]))
    if gone := store.list_removed(conn, case_id):
        story.append(Paragraph("Files removed from this case", H2))
        story.append(_table([["File", "Removed by", "When (UTC)", "Reason", "SHA-256 (first 16)"]] + [[P(g["original_name"], SMALL), P(g["removed_by"], SMALL), P(g["removed_at"][:16].replace("T", " "), SMALL),
                             P(g["reason"], SMALL), P(g["sha256"][:16], SMALL)] for g in gone], [45 * mm, 30 * mm, 28 * mm, W - 135 * mm, 32 * mm]))
    links = [l for l in store.entity_links(conn, case_id) if l["kind"] in ("UPI", "phone", "account", "txn")]
    if links:
        names = {f.file_id: f.original_name for f in files}
        story.append(Paragraph("Identifiers appearing in more than one file", H2))
        story.append(_table([["Kind", "Value", "Files"]] + [[P(l["kind"], SMALL), P(l["value"], SMALL),
                            P(", ".join(names[i] for i in l["file_ids"]), SMALL)] for l in links], [20 * mm, 50 * mm, W - 70 * mm]))
    from core import records, timeline   # imported here: only the case report needs them
    tl = timeline.build(conn, case_id)
    recs = store.list_record_files(conn, case_id)
    if recs:
        story.append(Paragraph("Comparison with bank and call records", H2))
        story.append(_table([["Record file", "Kind", "Rows", "SHA-256 (first 16)"]] + [[P(r["original_name"], SMALL), P(records.KINDS[r["kind"]], SMALL), P(r["n"], SMALL),
                            P(r["sha256"][:16], SMALL)] for r in recs], [W - 90 * mm, 35 * mm, 15 * mm, 40 * mm]))
        ms = records.match_payments(conn, case_id, tl)
        words = {"differ": "Does not match", "missing": "Not in records", "unclear": "Check by eye", "agree": "Matches"}
        if ms:
            story += [Spacer(1, 4), _table([["Result", "Details"]] + [[P(words[m.status], SMALL), P(f"{m.title}. {m.detail}", SMALL)] for m in ms], [30 * mm, W - 30 * mm])]
    clash = timeline.conflicts(tl)
    if clash:
        story.append(Paragraph("Contradictions between the files", H2))
        story.append(_table([["Contradiction", "Details"]] + [[P(x.title, SMALL), P(x.detail, SMALL)] for x in clash], [60 * mm, W - 60 * mm]))
    from core import leads
    linked = [x for x in leads.analyse(conn)["links"] if case_id in (x.a, x.b)]
    if linked:
        story.append(Paragraph("Possible links to other cases", H2))
        story.append(P("Leads for further enquiry, not proof of who committed an offence.", SMALL))
        rows = []
        for x in linked:
            o = store.get_case(conn, x.b if x.a == case_id else x.a)
            rows.append([P(f"#{o.case_id}: {o.title}", SMALL), P("; ".join(leads.describe(x)), SMALL)])
        story.append(_table([["Case", "What they share"]] + rows, [60 * mm, W - 60 * mm]))
    for f in files:
        story.append(PageBreak())
        story += _file_section(conn, f)
    story += [PageBreak()] + _limitations()
    pdf = _build(story, f"Satyapath case report - {case.title}")
    for f in files:
        store.log_custody(conn, f.file_id, "export", officer or "unknown", json.dumps({"report": "case", "case_id": case_id}))
    return pdf
