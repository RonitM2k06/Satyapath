"""Demo for the Scammer leads page: three made-up complaints that lead to the same scammer, and one unrelated case. All synthetic.
  Job fee  --same phone number--  Rent deposit  --same bank account--  Online task  --same messages--  Job fee
Usage: python scripts/make_linked_cases.py"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

import make_story_case as M  # noqa: E402

PHONE, PHONE2, ACCOUNT = "9000000011", "9000000014", "50100000000017"      # invented
PUSH = [("in", "Pay the refundable fee before 6 PM today", "11:05 AM"), ("in", "Your slot will be cancelled otherwise", "11:06 AM")]
CASES = [
    ("Job fee fraud (synthetic)", "job", "Placement Desk", "10 December 2026", [("in", "You are selected for the data entry job", "11:02 AM"), *PUSH, ("out", "Okay, paying now", "11:20 AM")],
     "\u20b94,500", "634411207815", "10 Dec 2026, 11:24 AM", "Placement Desk", "placement.desk61@demoupi",
     ["Date: 11 Dec 2026", "I paid a fee for a job that does not exist.", f"Caller's mobile: {PHONE}", "My mobile: 9000000012", "Complainant: Rohan Mehta"]),
    ("Rent deposit fraud (synthetic)", "rent", "Flat Owner", "13 December 2026", [("in", "The flat in Rohini is still available", "4:10 PM"), ("out", "Can I visit it tomorrow morning?", "4:12 PM"), ("in", "Send the token amount first please", "4:15 PM")],
     "\u20b912,000", "634716554208", "13 Dec 2026, 04:31 PM", "Flat Owner", "flat.rentals22@demoupi",
     ["Date: 14 Dec 2026", "I paid a deposit. The flat belongs to someone else.", f"Caller's mobile: {PHONE}", f"Balance paid to account number {ACCOUNT}", "My mobile: 9000000013", "Complainant: Farah Khan"]),
    ("Online task fraud (synthetic)", "task", "Task Manager", "16 December 2026", [("in", "You are selected for the hotel rating task", "11:32 AM"), *PUSH, ("out", "I have sent the amount", "11:49 AM")],
     "\u20b97,800", "635009871346", "16 Dec 2026, 11:47 AM", "Task Manager", "task.manager90@demoupi",
     ["Date: 17 Dec 2026", "I paid to join an online task and was then blocked.", f"Caller's mobile: {PHONE2}", f"Second payment to account number {ACCOUNT}", "My mobile: 9000000015", "Complainant: Deepak Yadav"]),
    ("Parking damage claim (synthetic, unrelated)", "parking", "Building Office", "15 December 2026", [("in", "Your car was scratched near gate two", "9:15 AM"), ("out", "Please share the camera footage with me", "9:22 AM")],
     "\u20b93,200", "634908812207", "15 Dec 2026, 06:05 PM", "City Garage", "city.garage35@demoupi",
     ["Date: 16 Dec 2026", "The other driver has not paid for the repair.", "My mobile: 9000000016", "Complainant: Sunita Das"]),
]


def make_files():
    out = []
    for title, key, who, day, msgs, amount, ref, when, payee, upi, lines in CASES:
        M.OUT = ROOT / "data" / "story" / "linked" / key
        M.OUT.mkdir(parents=True, exist_ok=True)
        M.chat(f"{key}_chat.jpg", who, day, msgs)
        M.receipt(f"{key}_receipt.jpg", amount, ref, when, payee, upi)
        d = lines[0][6:].split()
        M.letter(f"{key}_complaint.pdf", "Written Complaint", ["To: Cyber Cell (specimen)", *lines], f"D:202612{int(d[0]):02d}100000+05'30'")
        out.append((title, [M.OUT / f"{key}_{n}" for n in ("chat.jpg", "receipt.jpg", "complaint.pdf")]))
    return out


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    from core import intake, leads, pipeline
    from core.config import load_config, resolve
    from db import store
    cfg = load_config()
    conn = store.connect(resolve(cfg["paths"]["db"]))
    officer = (cfg.get("auth", {}).get("accounts") or [{"name": "Demo Officer"}])[0]["name"]
    for title, files in make_files():
        cid = store.create_case(conn, title, officer)
        intake.ingest(cid, files, officer, conn=conn)
        pipeline.analyse_case(cid, conn=conn, actor=officer)
        print(f"case #{cid}: {title}", flush=True)
    r = leads.analyse(conn)
    for x in r["links"]:
        print(f"link: #{x.a} and #{x.b}: " + "; ".join(leads.describe(x)))
    print("open the app and go to Scammer leads")
    conn.close()


if __name__ == "__main__":
    main()
