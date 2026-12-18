# Satyapath: Feature List

Priority: **P0** = must have for the demo · **P1** = should have · **P2** = stretch

## 1. Case & evidence intake
| # | Feature | Priority |
|---|---|---|
| 1.1 | Create a case (title, officer name) | P0 |
| 1.2 | Upload JPG / PNG / PDF, multiple files at once | P0 |
| 1.3 | Upload a ZIP of seized files (auto-extract) | P1 |
| 1.4 | PDF split into page images for analysis | P0 |
| 1.5 | SHA-256 hash of every original at ingest | P0 |
| 1.6 | Analysis runs on working copies only; originals untouched | P0 |
| 1.7 | Custody log: every ingest / analysis / review / export with actor + time | P0 |
| 1.8 | Re-verify hash on export (detects any change to the original) | P1 |

## 2. Module A: Template & emblem matching
| # | Feature | Priority |
|---|---|---|
| 2.1 | Reference library of verified logos, seals, letterheads | P0 |
| 2.2 | Detect logo/seal regions (OpenCV multi-scale matching) | P0 |
| 2.3 | YOLOv8n detector fine-tuned on emblem crops | P2 |
| 2.4 | CLIP/DINOv2 embedding similarity to nearest reference | P1 |
| 2.5 | Layout check: emblem position/size vs reference template | P2 |
| 2.6 | Officers can add new verified templates | P2 |

## 3. Module B: Tamper detection
| # | Feature | Priority |
|---|---|---|
| 3.1 | Error Level Analysis heatmap | P0 |
| 3.2 | Noise-residual / block-variance map | P1 |
| 3.3 | Copy-move detection (SIFT self-matching) with region boxes | P1 |
| 3.4 | Learned tamper localisation (TruFor) | P2 |
| 3.5 | Suspicious regions returned as bounding boxes | P0 |

## 4. Module C: Metadata forensics
| # | Feature | Priority |
|---|---|---|
| 4.1 | EXIF extraction (ExifTool) | P0 |
| 4.2 | Editing-software tags (Photoshop, Canva, PicsArt…) | P0 |
| 4.3 | Created vs modified date mismatch | P0 |
| 4.4 | Missing camera data on a claimed photo | P1 |
| 4.5 | PDF producer/creator, ModDate > CreationDate | P0 |
| 4.6 | PDF incremental-save (edited after creation) detection | P1 |

## 5. Module D: Text consistency
| # | Feature | Priority |
|---|---|---|
| 5.1 | OCR (Tesseract, English) with word boxes | P0 |
| 5.2 | Hindi OCR (`hin`) | P1 |
| 5.3 | Entity extraction: amount, date, UPI ID, IFSC, phone, UTR/txn ID, account no. | P0 |
| 5.4 | Rule checks: invalid IFSC, impossible dates, amount words ≠ digits, bad UTR format | P1 |
| 5.5 | Known scam-phrase flags | P2 |
| 5.6 | Low-OCR-confidence text marked "uncertain" | P1 |
| 5.7 | Cross-file entity linking (same UPI/phone across files) | P1 |
| 5.8 | Local LLM summary of findings (off by default) | P2 |

## 6. Fusion & verdict
| # | Feature | Priority |
|---|---|---|
| 6.1 | Combined score 0–100 from module scores | P0 |
| 6.2 | Verdict: Consistent / Needs review / Strong signs of tampering | P0 |
| 6.3 | Confidence level from agreement between modules | P1 |
| 6.4 | Weights tuned on labelled data, stored in config | P1 |
| 6.5 | Every finding linked to file + page + bbox + module + reason | P0 |

## 7. Officer review UI
| # | Feature | Priority |
|---|---|---|
| 7.1 | Triage list sorted by score (worst first) | P0 |
| 7.2 | Side-by-side original vs heatmap overlay | P0 |
| 7.3 | Findings panel with clickable regions | P1 |
| 7.4 | Accept / Reject / Correct each finding + note | P0 |
| 7.5 | Officer decision shown alongside the AI verdict | P0 |
| 7.6 | Filters by verdict / module | P1 |
| 7.7 | Entity link table across the case | P1 |

## 8. Report & export
| # | Feature | Priority |
|---|---|---|
| 8.1 | PDF report per file: hash, verdict, overlay, findings, officer decisions | P0 |
| 8.2 | Case-level summary report | P1 |
| 8.3 | Custody log appended to report | P0 |
| 8.4 | Limitations / "AI-assisted, not a ruling" note | P0 |
| 8.5 | JSON export of findings | P2 |

## 9. Evaluation & ops
| # | Feature | Priority |
|---|---|---|
| 9.1 | Synthetic labelled dataset generator | P0 |
| 9.2 | Eval script: precision, recall, F1, false-alarm rate, time/file | P0 |
| 9.3 | Per-tamper-type results breakdown | P1 |
| 9.4 | Fully offline operation (no cloud APIs) | P0 |
| 9.5 | One-command demo reset | P1 |
| 9.6 | CPU-only fallback mode | P1 |
| 9.7 | README with setup steps | P0 |

---

**P0 count = the minimum demo.** Get every P0 working end-to-end before starting any P1.
