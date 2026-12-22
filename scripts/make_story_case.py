"""Demo case for the Timeline page: a made-up "fake payment screenshot" fraud told by seven synthetic files,
a bank statement and call records.
A buyer pays Rs 5,000 for a laptop, edits the receipt to show Rs 50,000 and collects the goods. All names, apps and numbers are invented.
Usage: python scripts/make_story_case.py            (adds the case next to the existing ones; nothing is deleted)
       python scripts/make_story_case.py --files-only"""
import argparse
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

import pymupdf  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

import make_synthetic as S  # noqa: E402

OUT = ROOT / "data" / "story"
REF, REF2 = "635204418273", "635511907346"
BUYER_TEL, SELLER_TEL = "9000000001", "9000000002"      # invented
BUYER, SELLER = "vikram.rao27@demoupi", "neha.kulkarni41@demoupi"


def chat(name, contact, day, msgs):
    img = Image.new("RGB", (S.CHAT_W, S.CHAT_H), (229, 221, 213))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, S.CHAT_W, 90], fill=(7, 94, 84))
    d.ellipse([20, 20, 70, 70], fill=(190, 200, 200))
    d.text((90, 45), contact, font=S.F("bold", 24), fill="white", anchor="lm")
    d.rounded_rectangle([180, 103, 360, 135], radius=10, fill=(214, 233, 242))
    d.text((270, 119), day, font=S.F("reg", 16), fill=(60, 70, 80), anchor="mm")
    y = 150
    for side, text, tm in msgs:
        bw = int(max(d.textlength(text, font=S.F("reg", 20)), 90)) + 40
        bx = 20 if side == "in" else S.CHAT_W - 20 - bw
        d.rounded_rectangle([bx, y, bx + bw, y + 70], radius=12, fill=(255, 255, 255) if side == "in" else (220, 248, 198))
        d.text((bx + 16, y + 10), text, font=S.F("reg", 20), fill=(20, 20, 20))
        d.text((bx + bw - 12, y + 62), tm, font=S.F("reg", 15), fill=(90, 100, 90), anchor="rd")
        y += 86
    d.text((270, 780), "Synthetic specimen", font=S.F("reg", 13), fill=(130, 130, 130), anchor="mm")
    S.save_jpeg(img, OUT / name, 92)


def receipt(name, amount, ref, when, payee, upi, edited_amount=None):
    """The app's own receipt; with edited_amount the figure is replaced afterwards, as someone would in an editor."""
    img = Image.new("RGB", (S.UPI_W, S.UPI_H), (243, 244, 249))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, S.UPI_W, 110], fill=(40, 30, 100))
    d.text((30, 55), "PayEasy", font=S.F("bold", 30), fill="white", anchor="lm")
    d.ellipse([226, 150, 314, 238], fill=(36, 160, 90))
    d.line([(246, 196), (264, 214), (296, 176)], fill="white", width=9)
    d.text((270, 262), "Payment Successful", font=S.F("bold", 28), fill=(30, 30, 40), anchor="ma")
    d.text((270, 310), amount, font=S.F("bold", 64), fill=(20, 20, 30), anchor="ma")
    d.rounded_rectangle([30, 420, S.UPI_W - 30, 840], radius=18, fill="white")
    for i, (label, val) in enumerate(zip(S.UPI_LABELS["en"], (payee, upi, ref, when, "Success"))):
        d.text((60, 440 + i * 76), label, font=S.F("reg", 17), fill=(120, 124, 140))
        d.text((60, 466 + i * 76), val, font=S.F("reg", 23), fill=(25, 25, 35))
    d.text((270, 880), "Powered by PayEasy (synthetic specimen)", font=S.F("reg", 15), fill=(150, 150, 160), anchor="ma")
    img = S.jpeg_rt(img, 92)
    if edited_amount:
        S.patch_text(img, (270, 310), "ma", amount, edited_amount, S.F("bold", 64), S.F("altb", 66), (243, 244, 249), (20, 20, 30), 62, 0.35)
    S.save_jpeg(img, OUT / name, 92)


def letter(name, title, rows, created):
    doc = pymupdf.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((60, 80), title, fontsize=18, fontname="hebo")
    p.insert_text((60, 100), "Synthetic specimen - not a real document", fontsize=9)
    for i, t in enumerate(rows):
        p.insert_text((60, 145 + 26 * i), t, fontsize=12)
    doc.set_metadata({"producer": "Demo Bank Document Service", "creationDate": created, "modDate": created, "title": title})
    doc.save(OUT / name)


def note(name):
    img = Image.new("RGB", (760, 420), (250, 248, 240))
    d = ImageDraw.Draw(img)
    for i, t in enumerate(["DELIVERY NOTE", "Item: Laptop, 14 inch, used", "Received by: Vikram Rao", "Condition: good, charger included", "Synthetic specimen"]):
        d.text((50, 50 + 62 * i), t, font=S.F("bold" if i == 0 else "reg", 28 if i == 0 else 24), fill=(40, 40, 50))
    S.save_jpeg(img, OUT / name, 92)


def make_records():
    """The bank's and the telecom company's side of the story. The second receipt (21 Dec) is not in the statement: it was never paid."""
    bank = ["DEMO BANK - STATEMENT OF ACCOUNT (SYNTHETIC SPECIMEN),,,,,", "Account holder: Neha Kulkarni,,,,,", "Period: 15/12/2026 to 22/12/2026,,,,,", "",
            "Txn Date,Time,Narration,UTR / Ref No,Debit,Credit",
            '15/12/2026,09:12,UPI/demo.grocer@demoupi,634904410921,840.00,', '17/12/2026,18:40,UPI/anita.sharma12@demoupi,635104417730,,"1,200.00"',
            f'18/12/2026,10:51,UPI/{BUYER},{REF},,"5,000.00"', '19/12/2026,13:05,UPI/demo.power@demoupi,635304419004,"2,310.00",',
            '22/12/2026,08:30,UPI/demo.grocer@demoupi,635604412288,415.00,']
    calls = ["Calling No,Called No,Date,Time,Dur(s),Call Type"] + [f"{a},{b},{d},{t},{s},{k}" for a, b, d, t, s, k in (
        (BUYER_TEL, SELLER_TEL, "18-Dec-2026", "10:20:14", 186, "Voice"), (BUYER_TEL, SELLER_TEL, "18-Dec-2026", "10:49:02", 74, "Voice"),
        ("9000000003", SELLER_TEL, "18-Dec-2026", "16:10:40", 52, "Voice"), (SELLER_TEL, BUYER_TEL, "19-Dec-2026", "09:50:11", 0, "Voice"),
        (SELLER_TEL, BUYER_TEL, "19-Dec-2026", "18:02:37", 0, "Voice"), (SELLER_TEL, BUYER_TEL, "20-Dec-2026", "10:15:09", 0, "Voice"))]
    out = [OUT / "bank_statement.csv", OUT / "call_records.csv"]
    for p, rows in zip(out, (bank, calls)):
        p.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return out


def make_files():
    OUT.mkdir(parents=True, exist_ok=True)
    chat("chat_deal.jpg", "Vikram Rao", "18 December 2026", [
        ("in", "Is the laptop still available?", "10:12 AM"), ("out", "Yes. Price is Rs 50,000", "10:15 AM"),
        ("in", "Okay, sending the money now", "10:41 AM"), ("in", "Paid. Screenshot sent", "10:58 AM"),
        ("out", "Got it. Come and collect", "11:20 AM")])
    receipt("buyer_receipt.jpg", "\u20b95,000", REF, "18 Dec 2026, 10:51 AM", "Neha Kulkarni", SELLER, "\u20b950,000")
    letter("bank_credit_advice.pdf", "Credit Advice", [
        "Demo Bank", "Account holder: Neha Kulkarni", "Date: 18 Dec 2026, 10:51 AM", "Amount: Rs. 5,000.00", f"UPI Ref: {REF}", f"From: {BUYER}"],
        "D:20261218105200+05'30'")
    note("delivery_note.jpg")
    chat("chat_after_delivery.jpg", "Vikram Rao", "19 December 2026", [
        ("out", "Bank shows only Rs 5,000", "9:05 AM"), ("in", "App problem. Wait two days", "9:40 AM"), ("out", "Please send the balance today", "9:42 AM")])
    letter("complaint.pdf", "Written Complaint", [
        "To: Cyber Cell (specimen)", "Date: 20 Dec 2026", "I sold a laptop for Rs. 50,000.00 and received a payment screenshot.",
        "My bank received a smaller amount. The buyer does not answer calls.", f"Buyer mobile: {BUYER_TEL}", f"My mobile: {SELLER_TEL}", "Complainant: Neha Kulkarni"], "D:20261220113000+05'30'")
    receipt("second_receipt.jpg", "\u20b945,000", REF2, "21 Dec 2026, 08:14 PM", "Neha Kulkarni", SELLER)
    return [OUT / n for n in ("chat_deal.jpg", "buyer_receipt.jpg", "bank_credit_advice.pdf", "delivery_note.jpg",
                              "chat_after_delivery.jpg", "complaint.pdf", "second_receipt.jpg")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--files-only", action="store_true")
    a = ap.parse_args()
    random.seed(7)
    files, tables = make_files(), make_records()
    print(f"{len(files)} synthetic documents and {len(tables)} record files in {OUT}")
    if a.files_only:
        return
    from core import intake, pipeline, records, timeline
    from core.config import load_config, resolve
    from db import store
    cfg = load_config()
    conn = store.connect(resolve(cfg["paths"]["db"]))
    officer = (cfg.get("auth", {}).get("accounts") or [{"name": "Demo Officer"}])[0]["name"]
    cid = store.create_case(conn, "Fake payment screenshot (synthetic)", officer)
    intake.ingest(cid, files, officer, conn=conn)
    for r in pipeline.analyse_case(cid, conn=conn, actor=officer):
        print(f"{store.get_file(conn, r.file_id).original_name:<28}{r.score:>5.0f}  {r.verdict}")
    for p in tables:
        t = records.read_table(p.name, p.read_bytes())
        kind = records.guess_kind(t.columns)
        rows, _ = records.parse(t, kind, records.guess_columns(t.columns, kind))
        records.save(conn, cid, p.name, p.read_bytes(), kind, rows, officer)
    tl = timeline.build(conn, cid)
    print(f"timeline: {len(tl['dated'])} dated entries, {len(tl['undated'])} undated, {len(tl['silent'])} files without a date")
    for x in records.as_conflicts(records.match_payments(conn, cid, tl)) + timeline.conflicts(tl):
        print("contradiction:", x.title, "|", x.detail)
    print(f"case #{cid} ready: open the app, pick it in the sidebar, go to Timeline and Records")
    conn.close()


if __name__ == "__main__":
    main()
