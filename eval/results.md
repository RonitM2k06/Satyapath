# Satyapath evaluation: TEST split (30 files)

Synthetic data only. The fusion model was fitted on the TUNE split; this split was not used for any tuning.
A file counts as *flagged* when its fused score >= 40 (verdicts "Needs review" and "Strong signs of tampering"). AI-assisted: an officer decides on every file.

| metric | value |
|---|---|
| precision | 0.71 (10/14) |
| recall | 0.67 (10/15) |
| F1 | 0.69 |
| false-alarm rate | 0.27 (4/15 genuine files flagged) |
| seconds per file | 1.9 (mean, modules ['A', 'B', 'C', 'D'], CPU) |
| "Strong signs" verdicts | 9 files, of which 9 truly tampered |

## Confusion matrix

| | flagged | not flagged |
|---|---|---|
| tampered | 10 (TP) | 5 (FN) |
| genuine | 4 (FP) | 11 (TN) |

## Recall per tamper type

| type | files | flagged | recall |
|---|---|---|---|
| chat_edit | 2 | 0 | 0.00 |
| copy_move | 2 | 2 | 1.00 |
| emblem_recolour | 2 | 2 | 1.00 |
| emblem_swap | 1 | 1 | 1.00 |
| pdf_incremental | 3 | 3 | 1.00 |
| subtle | 1 | 0 | 0.00 |
| upi_edit | 4 | 2 | 0.50 |

## False alarms per document kind (genuine files)

| kind | genuine | flagged |
|---|---|---|
| cert | 2 | 0 |
| chat | 2 | 0 |
| notice | 3 | 3 |
| pdf | 3 | 0 |
| upi | 5 | 1 |

## Examples

### True positive (highest score)

`cert_copymove_03.jpg` (copy_move): score 87.3, Strong signs of tampering, confidence high, modules {'A': 0.0, 'B': 0.967, 'C': 0.9, 'D': 0.0}

Label notes: cloned stamp; source bbox=540 400 170 170; forge=nosave-aligned8 (patch at other JPEG quality, saved at same q92); exif=software=Canva dates

Top findings:
- B:copy_move (0.97) Copy-move: this region (x=544, y=277, w=165, h=292) duplicates another part of the same page (x=336, y=241, w=
- B:copy_move_source (0.97) Copy-move source of the region at x=544, y=277, w=165, h=292 (finding 8). Copy-move: this region (x=544, y=277
- C:editing_software (0.80) [HIGH] Software = 'Canva': the file was last written by image-editing software (canva).

### False alarm (highest score)

`upi_lowq_02.jpg` (none): score 55.2, Needs review, confidence low, modules {'A': 0.0, 'B': 0.714, 'C': 0.0, 'D': 0.0}

Label notes: genuine re-saved at JPEG q=25 and downscaled; exif=none

Top findings:
- B:jpeg_grid (0.71) JPEG grid/quantisation: this region carries an earlier JPEG compression lattice (different 8x8 grid offset and

### Miss (lowest score)

`chat_edit_01.jpg` (chat_edit): score 26.6, Consistent, confidence medium, modules {'A': 0.0, 'B': 0.0, 'C': 0.0, 'D': 0.0}

Label notes: altered message text lang=en; forge=nosave-offset-grid (patch at other JPEG quality, saved at same q92); exif=stripped

Top findings:
- (no findings with score > 0)

## All files

| file | label | type | score | verdict | confidence | B | C | D |
|---|---|---|---|---|---|---|---|---|
| cert_copymove_03.jpg | tampered | copy_move | 87.3 | Strong signs of tampering | high | 0.97 | 0.90 | 0.00 |
| notice_swap_01.jpg | tampered | emblem_swap | 86.7 | Strong signs of tampering | high | 0.36 | 0.90 | 0.00 |
| notice_recolour_02.jpg | tampered | emblem_recolour | 86.6 | Strong signs of tampering | high | 0.47 | 0.90 | 0.00 |
| cert_copymove_01.jpg | tampered | copy_move | 81.4 | Strong signs of tampering | medium | 0.00 | 0.92 | 0.00 |
| pdf_incremental_01.pdf | tampered | pdf_incremental | 80.2 | Strong signs of tampering | high | 0.00 | 0.84 | 0.80 |
| upi_edit_03.jpg | tampered | upi_edit | 79.9 | Strong signs of tampering | medium | 0.00 | 0.92 | 0.00 |
| upi_edit_04.jpg | tampered | upi_edit | 79.4 | Strong signs of tampering | medium | 0.00 | 0.90 | 0.00 |
| pdf_incremental_03.pdf | tampered | pdf_incremental | 79.2 | Strong signs of tampering | high | 0.00 | 0.80 | 0.80 |
| pdf_incremental_05.pdf | tampered | pdf_incremental | 78.0 | Strong signs of tampering | medium | 0.00 | 0.84 | 0.00 |
| notice_recolour_03.jpg | tampered | emblem_recolour | 61.8 | Needs review | medium | 0.56 | 0.00 | 0.00 |
| upi_lowq_02.jpg | genuine | none | 55.2 | Needs review | low | 0.71 | 0.00 | 0.00 |
| notice_genuine_02.jpg | genuine | none | 47.1 | Needs review | low | 0.52 | 0.00 | 0.00 |
| notice_genuine_04.jpg | genuine | none | 43.2 | Needs review | low | 0.43 | 0.00 | 0.00 |
| notice_genuine_03.jpg | genuine | none | 42.9 | Needs review | low | 0.43 | 0.00 | 0.00 |
| cert_genuine_01.jpg | genuine | none | 26.6 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| cert_genuine_02.jpg | genuine | none | 26.6 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| chat_edit_01.jpg | tampered | chat_edit | 26.6 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| chat_edit_03.jpg | tampered | chat_edit | 26.6 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| chat_genuine_04.jpg | genuine | none | 26.6 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| chat_lowq_01.jpg | genuine | none | 26.6 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| pdf_genuine_01.pdf | genuine | none | 26.6 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| pdf_genuine_02.pdf | genuine | none | 26.6 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| pdf_genuine_05.pdf | genuine | none | 26.6 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_edit_01.jpg | tampered | upi_edit | 26.6 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_edit_07.jpg | tampered | upi_edit | 26.6 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_genuine_01.jpg | genuine | none | 26.6 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_genuine_05.jpg | genuine | none | 26.6 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_genuine_06.jpg | genuine | none | 26.6 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_genuine_07.jpg | genuine | none | 26.6 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_subtle_01.jpg | tampered | subtle | 26.6 | Consistent | medium | 0.00 | 0.00 | 0.00 |

## Limits

- 30 synthetic files: every percentage moves by ~3 points per file. Treat these as a smoke test, not a benchmark.
- Forgeries re-saved once at a lower quality, resampled pastes and PDF text edits leave little pixel evidence; the `subtle` file is designed to be undetectable by forensics alone.
- Genuine notices are still the main false-alarm source. Header rules are now filtered in Module B and seals are verified by Module A (their B scores fell from 0.79-0.85 to 0.43-0.52), but the notices stay just above the flag line: the curvy signature stroke is not a straight line, and Module A's coarse search does not find every fine-detail emblem. `upi_lowq_02` is a JPEG-grid false alarm on a heavily recompressed genuine file. Because these causes were read off this split, any further change needs a fresh held-out set.
