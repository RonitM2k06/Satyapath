# Satyapath: Build Roadmap

**Event:** Surakshit Bharat Innovation Challenge (BPR&D–CDTI × Amity), 36-hour finale, 22–23 Dec 2026
**Product:** AI-powered authenticity and tampering analysis for digital evidence (documents, images, screenshots)
**Principle:** something must be demo-able end-to-end at every stage. Build the full pipeline thin first, then deepen each module.

> **Rule check first:** the guidelines say to "check the organizers' rules before bringing an existing prototype." Email the contact in the selection notice and ask whether pre-written code is allowed. If it is not, do everything in Phases 0–1 (data, refs, environment, design) and treat any code written before the event as practice that you rebuild at the venue.

---

## 0. Repository layout

```
satyapath/
├── app/                 # Streamlit UI
│   ├── Home.py          # case list / create case
│   ├── 1_Upload.py
│   ├── 2_Triage.py
│   ├── 3_Review.py
│   └── 4_Report.py
├── core/
│   ├── intake.py        # ingest, unzip, PDF→pages, working copy, SHA-256, custody log
│   ├── tamper.py        # Module B: ELA, noise residual, copy-move, (TruFor)
│   ├── meta.py          # Module C: EXIF / PDF metadata & edit history
│   ├── template.py      # Module A: logo/seal detection + embedding match + layout
│   ├── text.py          # Module D: OCR, entities, rule checks, cross-file links
│   ├── fusion.py        # score fusion → verdict + confidence
│   ├── report.py        # PDF report
│   └── models.py        # dataclasses: Case, EvidenceFile, Finding, Review
├── db/
│   ├── schema.sql
│   └── store.py         # SQLite access layer
├── refs/                # verified reference logos/seals/letterheads + refs.json
├── data/
│   ├── raw_templates/   # clean source templates for synthetic generation
│   ├── synthetic/       # generated test set
│   └── labels.csv       # file, is_tampered, tamper_type, region bbox, notes
├── scripts/
│   ├── make_synthetic.py
│   ├── build_ref_index.py
│   └── demo_reset.sh
├── eval/
│   └── evaluate.py      # precision / recall / F1 / time per file / confusion matrix
├── tests/
├── requirements.txt
├── README.md            # setup steps (judges/organizers may ask to run it)
└── config.yaml          # fusion weights, thresholds, paths
```

---

## 1. Data model (SQLite)

| Table | Key fields |
|---|---|
| `cases` | case_id, title, officer_name, created_at |
| `files` | file_id, case_id, original_name, sha256, working_path, mime, pages, ingested_at |
| `custody_log` | log_id, file_id, action (ingest/analyse/review/export), actor, timestamp, details |
| `findings` | finding_id, file_id, page, module (A/B/C/D), type, score 0–1, bbox (x,y,w,h), reason, evidence_ref |
| `results` | file_id, score 0–100, verdict, confidence, module_scores JSON |
| `reviews` | review_id, finding_id, officer, decision (accept/reject/correct), note, timestamp |
| `entities` | entity_id, file_id, page, kind (UPI/IFSC/phone/amount/date/txn/account), value, bbox |

Each finding must point back to **file + page + bbox** (guideline: "link findings to the original evidence").

---

## 2. Phased plan

### Phase 0: Setup (18 Dec night) · ~3 h
- [ ] Email the organisers about pre-built code
- [ ] Create the repo and branches; add every teammate
- [ ] Environment on the RTX 4050 laptop: Python 3.11, PyTorch + CUDA, OpenCV, PyMuPDF, pypdf, pyexiftool + ExifTool binary, Tesseract (+ `hin` language data), Streamlit, ReportLab, open_clip / transformers, ultralytics
- [ ] Download every model weight locally (CLIP ViT-B/32, YOLOv8n, TruFor if used); the venue Wi-Fi may be unreliable
- [ ] `requirements.txt`, `README.md` setup steps, `config.yaml`

**Exit:** `streamlit run app/Home.py` opens a blank app on every teammate's laptop.

### Phase 1: Data & references (19 Dec) · ~6 h
- [ ] **Reference library (`refs/`)**: about 20 verified items: state/central police emblems, 6–8 major bank logos, UIDAI, MHA/ministry letterheads, NPCI/UPI marks. `refs.json` holds name, issuer, image path and expected layout position
- [ ] **Synthetic dataset (`scripts/make_synthetic.py`)**: about 60 files, 50% genuine and 50% tampered:
  - Edited UPI payment screenshots (amount, name, UTR changed)
  - Chat screenshots with altered messages or timestamps
  - Fake notices with a swapped or recoloured logo or seal
  - Copy-move forgeries (cloned stamp or signature)
  - PDFs edited after creation (incremental save)
  - Genuine re-saved / compressed images, to measure **false alarms**
  - At least 2 deliberately hard cases the system is expected to miss
- [ ] `labels.csv` with ground truth (tampered?, type, region)
- [ ] Split into a **tune** half and a **test** half

**Exit:** dataset and labels are committed, and the ref index builds.
All demo data is **synthetic**. No real case material anywhere (guideline requirement).

### Phase 2: Thin end-to-end pipeline (19–20 Dec) · ~6 h
- [ ] `intake.py`: upload → unzip → PDF pages → working copy → SHA-256 → custody log
- [ ] `tamper.py` ELA only
- [ ] `meta.py` basic EXIF software/date checks
- [ ] `fusion.py` simple average → verdict
- [ ] UI: Upload → Triage list → Review page showing the original + ELA heatmap
- [ ] `report.py` minimal PDF

**Exit (the most important milestone):** one file goes from upload to a report with a heatmap and a hash. This is the fallback demo.

### Phase 3: Deepen the modules (20–21 Dec) · ~10 h, in parallel
- **Module B: tamper**
  - [ ] Noise residual map (median-filter residual, block variance)
  - [ ] Copy-move: SIFT keypoints → self-matching → clustered regions → bbox
  - [ ] Optional: TruFor heatmap (drop it if it isn't stable on the 4050 by 21 Dec noon)
  - [ ] Combine into a module score and regions
- **Module C: metadata**
  - [ ] Editor software tags (Photoshop, Canva, PicsArt, Snapseed…)
  - [ ] Created vs modified mismatch; missing camera data on a "photo"
  - [ ] PDF: incremental updates, producer/creator, ModDate > CreationDate
- **Module A: template**
  - [ ] Logo/seal localisation (YOLOv8n fine-tuned on about 100 crops, **or** multi-scale OpenCV template matching as the fallback)
  - [ ] CLIP embedding → cosine similarity to nearest reference
  - [ ] Layout check: position and size relative to the reference template
- **Module D: text**
  - [ ] Tesseract OCR (eng + hin) with word boxes and confidence
  - [ ] Regex entities: amount, date, UPI ID, IFSC, phone, UTR/txn ID, account no.
    - Tesseract reads the rupee sign ₹ as "=" (seen on the synthetic UPI screenshots), (and as "~" after 2x upscaling), so amount patterns must accept `₹`, `=`, `~`, `%`, `Rs`, `Rs.` and `INR`
  - [ ] Rules: invalid IFSC format, impossible dates, amount words ≠ digits, UTR length/format, known scam phrases
  - [ ] Low-OCR-confidence regions flagged as "uncertain", not as fraud
  - [ ] Cross-file linking: the same UPI ID, phone number or account across files
  - [ ] Optional: local LLM (Ollama) summary of findings, **off by default**

**Exit:** all 4 modules produce findings with bounding boxes on the test set.

### Phase 4: Fusion, review & report (21 Dec) · ~5 h
- [ ] Fusion weights tuned on the tune half (logistic regression or grid search), saved to `config.yaml`
- [ ] Verdict bands: **Consistent / Needs review / Strong signs of tampering**
- [ ] Confidence = agreement between modules (high/medium/low)
- [ ] Review page: per-finding **Accept / Reject / Correct + note**, logged to `reviews` + `custody_log`
- [ ] Final verdict shows the officer's decision alongside the AI's
- [ ] Batch triage sorted by score, with filters by verdict and module
- [ ] Entity link view (table: entity → files it appears in)
- [ ] Report PDF: case info, file hash, original vs overlay, findings table with page/bbox, officer decisions, custody log, limitations note

**Exit:** a complete officer workflow on a 10-file case.

### Phase 5: Evaluation & hardening (21 Dec night) · ~3 h
- [ ] `eval/evaluate.py` on the test half: precision, recall, F1, false-alarm rate, mean time per file
- [ ] Per-tamper-type breakdown (screenshot edits vs logo swaps vs PDF edits)
- [ ] Document 1 true finding, 1 false alarm and 1 miss for the pitch
- [ ] `scripts/demo_reset.sh`: wipe the DB and reload the demo case in one command
- [ ] Offline test: switch Wi-Fi off and run the full demo
- [ ] Back up to 2 USB drives plus a second laptop

**Exit:** real measured numbers and a demo that runs offline.

### Phase 6: Finale (22–23 Dec)
| Time | Goal |
|---|---|
| D1 09:00–12:00 | Set up on the venue laptops; run the demo case end-to-end |
| D1 17:00 Mentor round 1 | Show the workflow, one test result, one specific question |
| D1 night | Fix mentor feedback; add stretch features if stable |
| D2 08:30 Mentor round 2 | Show metrics, the false alarm, the miss, and changes made |
| D2 11:30–16:30 | Feature freeze → test → rehearse the pitch 3× |
| D2 17:00 | Pitch + demo + jury Q&A; hand off files as instructed |

---

## 3. Team split (5–6 people)

| Role | Owns |
|---|---|
| **Ronit (lead / ML)** | Modules A & B, fusion, evaluation |
| Backend | intake, DB, custody log, report.py |
| Frontend | Streamlit pages, review UX, overlays |
| Text/OCR | Module D, entity linking, Hindi OCR |
| Data | synthetic generator, refs library, labels, test runs |
| Pitch | slides, demo script, metrics slide, Q&A prep (can be shared with Data) |

Daily sync: 15 minutes at 10:00 and 22:00. Merge to `main` only when tests pass.

---

## 4. Cut list (if time runs short, drop in this order)
1. TruFor learned heatmap → keep ELA + noise + copy-move
2. YOLO fine-tune → use OpenCV template matching
3. Local LLM summary
4. Entity cross-file link view
5. Layout check in Module A

**Never cut:** hashing/custody, ELA, metadata, the officer review step, the source-linked report, the metrics.

---

## 5. Risks

| Risk | Mitigation |
|---|---|
| Pre-built code not allowed | Ask organisers now; keep data/refs/design ready either way |
| GPU / CUDA issues at venue | All modules except TruFor/CLIP run on CPU; test CPU-only mode |
| No internet at venue | All weights local; no cloud APIs in the pipeline |
| False positives on compressed screenshots | Fusion needs agreement between modules; show evidence and confidence |
| Hindi / regional OCR quality | Tesseract `hin`; mark low-confidence text as uncertain |
| Demo crash | `demo_reset.sh`, pre-recorded screen video as last resort |

---

## 6. Pitch checklist (from the guidelines)
- [ ] Start with the user (investigating officer) and the evidence problem
- [ ] Walk through: sample input → AI output → the officer's verification step
- [ ] What we built vs reused (disclose Auditra lineage and libraries)
- [ ] Measured results (separate from expected benefits)
- [ ] Known limitations and one failure case
- [ ] What's needed for real deployment (real templates from issuers, validation on case data, SOP integration)
