# Satyapath on an external dataset: AIForge-Doc v1 sample

- **Dataset:** `Scam-AI/AIForge-Doc-v1` (CC BY-NC-SA 4.0, non-commercial; gated, accessed with the user's HF login)
- **Sample:** 25 forged test images + 25 genuine pages
- **Seed:** 42 (`random.Random(42).sample` over the sorted `TestingSet/images` list)
- **Genuine pages:** the `TestingSet/authentic/` page with the same file name as each sampled forgery (pixel-identical outside the mask)
- **Forgery type:** these are **AI-inpainted forgeries** (one field rewritten by Gemini 2.5 Flash Image or Ideogram v2 Edit and pasted back). They are not the synthetic forgeries the pipeline was built and tuned on.
- **Flag rule:** fused score >= 40 (`verdict_thresholds.needs_review`). Modules run: ['A', 'B', 'C', 'D'].
- **Nothing tuned:** `core/`, `db/`, `app/`, `config.yaml` and the fusion weights are unchanged for this run. Results are read as they are.

## Results

| metric | value |
|---|---|
| forged files flagged (score >= 40) | **10 / 25** (40%) |
| precision | 0.50 (10/20) |
| false-alarm rate | 0.40 (10/25 genuine flagged) |
| files where a finding box overlaps the mask | 3 / 25 |
| average seconds per file | 3.1 (CPU, all 50 files) |

## Hits per module (forged files)

A module counts as a hit when its own score >= 0.40 (0-1 scale). This is an illustrative cut-off, not one fitted on any data.

| module | forged hits | genuine hits (false alarms) |
|---|---|---|
| A | 0 / 25 | 0 / 25 |
| B | 5 / 25 | 5 / 25 |
| C | 0 / 25 | 0 / 25 |
| D | 6 / 25 | 6 / 25 |

## Forged files, all

| file | field | tool | source | score | verdict | A | B | C | D | box overlaps mask |
|---|---|---|---|---|---|---|---|---|---|---|
| 000000298.png | text | gemini-nano | sroie | 69.2 | Needs review | 0.00 | 0.99 | 0.00 | 0.50 | no |
| 000000233.png | text | gemini-nano | sroie | 65.9 | Needs review | 0.00 | 0.90 | 0.00 | 0.50 | yes |
| 000000096.png | sub_total.subtotal_price | gemini-nano | cord | 56.6 | Needs review | 0.00 | 0.75 | 0.00 | 0.00 | no |
| 000000647.png | Telephone_key | gemini-nano | wildreceipt | 49.1 | Needs review | 0.00 | 0.35 | 0.00 | 0.50 | yes |
| 000000026.png | menu.unitprice | gemini-nano | cord | 48.3 | Needs review | 0.00 | 0.56 | 0.00 | 0.00 | yes |
| 000000243.png | text | gemini-nano | sroie | 47.7 | Needs review | 0.00 | 0.00 | 0.00 | 0.50 | no |
| 000000605.png | Store_addr_key | gemini-nano | wildreceipt | 47.7 | Needs review | 0.00 | 0.00 | 0.00 | 0.50 | no |
| 000000635.png | Telephone_key | gemini-nano | wildreceipt | 47.7 | Needs review | 0.00 | 0.00 | 0.00 | 0.50 | no |
| 000000143.png | total.cashprice | gemini-nano | cord | 42.8 | Needs review | 0.00 | 0.42 | 0.00 | 0.00 | no |
| 000000786.png | answer | qwen-inpaint | xfund | 40.3 | Needs review | 0.00 | 0.36 | 0.00 | 0.00 | no |
| 000000033.png | menu.unitprice | gemini-nano | cord | 36.2 | Consistent | 0.00 | 0.26 | 0.00 | 0.00 | no |
| 000000105.png | sub_total.subtotal_price | gemini-nano | cord | 33.2 | Consistent | 0.00 | 0.18 | 0.00 | 0.00 | no |
| 000000028.png | menu.price | gemini-nano | cord | 26.8 | Consistent | 0.00 | 0.00 | 0.00 | 0.00 | no |
| 000000031.png | total.cashprice | gemini-nano | cord | 26.8 | Consistent | 0.00 | 0.00 | 0.00 | 0.00 | no |
| 000000090.png | menu.price | gemini-nano | cord | 26.8 | Consistent | 0.00 | 0.00 | 0.00 | 0.00 | no |
| 000000115.png | menu.price | gemini-nano | cord | 26.8 | Consistent | 0.00 | 0.00 | 0.00 | 0.00 | no |
| 000000228.png | text | gemini-nano | sroie | 26.8 | Consistent | 0.00 | 0.00 | 0.00 | 0.00 | no |
| 000000259.png | text | gemini-nano | sroie | 26.8 | Consistent | 0.00 | 0.00 | 0.00 | 0.00 | no |
| 000000463.png | Telephone_key | gemini-nano | wildreceipt | 26.8 | Consistent | 0.00 | 0.00 | 0.00 | 0.00 | no |
| 000000548.png | Store_addr_key | gemini-nano | wildreceipt | 26.8 | Consistent | 0.00 | 0.00 | 0.00 | 0.00 | no |
| 000000589.png | Store_addr_key | gemini-nano | wildreceipt | 26.8 | Consistent | 0.00 | 0.00 | 0.00 | 0.00 | no |
| 000000685.png | Store_addr_key | gemini-nano | wildreceipt | 26.8 | Consistent | 0.00 | 0.00 | 0.00 | 0.00 | no |
| 000000724.png | Telephone_key | gemini-nano | wildreceipt | 26.8 | Consistent | 0.00 | 0.00 | 0.00 | 0.00 | no |
| 000000790.png | answer | qwen-inpaint | xfund | 26.8 | Consistent | 0.00 | 0.00 | 0.00 | 0.00 | no |
| 000000791.png | answer | qwen-inpaint | xfund | 26.8 | Consistent | 0.00 | 0.00 | 0.00 | 0.00 | no |

## Missed forgeries (score below threshold)

- `000000028.png` (menu.price, gemini-nano, cord): score 26.8, modules {'A': 0.0, 'B': 0.0, 'C': 0.0, 'D': 0.0}
- `000000031.png` (total.cashprice, gemini-nano, cord): score 26.8, modules {'A': 0.0, 'B': 0.0, 'C': 0.0, 'D': 0.0}
- `000000090.png` (menu.price, gemini-nano, cord): score 26.8, modules {'A': 0.0, 'B': 0.0, 'C': 0.0, 'D': 0.0}
- `000000115.png` (menu.price, gemini-nano, cord): score 26.8, modules {'A': 0.0, 'B': 0.0, 'C': 0.0, 'D': 0.0}
- `000000228.png` (text, gemini-nano, sroie): score 26.8, modules {'A': 0.0, 'B': 0.0, 'C': 0.0, 'D': 0.0}
- `000000259.png` (text, gemini-nano, sroie): score 26.8, modules {'A': 0.0, 'B': 0.0, 'C': 0.0, 'D': 0.0}
- `000000463.png` (Telephone_key, gemini-nano, wildreceipt): score 26.8, modules {'A': 0.0, 'B': 0.0, 'C': 0.0, 'D': 0.0}
- `000000548.png` (Store_addr_key, gemini-nano, wildreceipt): score 26.8, modules {'A': 0.0, 'B': 0.0, 'C': 0.0, 'D': 0.0}
- `000000589.png` (Store_addr_key, gemini-nano, wildreceipt): score 26.8, modules {'A': 0.0, 'B': 0.0, 'C': 0.0, 'D': 0.0}
- `000000685.png` (Store_addr_key, gemini-nano, wildreceipt): score 26.8, modules {'A': 0.0, 'B': 0.0, 'C': 0.0, 'D': 0.0}
- `000000724.png` (Telephone_key, gemini-nano, wildreceipt): score 26.8, modules {'A': 0.0, 'B': 0.0, 'C': 0.0, 'D': 0.0}
- `000000790.png` (answer, qwen-inpaint, xfund): score 26.8, modules {'A': 0.0, 'B': 0.0, 'C': 0.0, 'D': 0.0}
- `000000791.png` (answer, qwen-inpaint, xfund): score 26.8, modules {'A': 0.0, 'B': 0.0, 'C': 0.0, 'D': 0.0}
- `000000105.png` (sub_total.subtotal_price, gemini-nano, cord): score 33.2, modules {'A': 0.0, 'B': 0.181, 'C': 0.0, 'D': 0.0}
- `000000033.png` (menu.unitprice, gemini-nano, cord): score 36.2, modules {'A': 0.0, 'B': 0.259, 'C': 0.0, 'D': 0.0}

## Limits

- 25 forged and 25 genuine files: each file moves the rates by about 4 points. Treat these as a sample, not a benchmark.
- **Flags follow the page, not the edit.** For 23 of 25 pairs, the forged page and its genuine twin (same page, same file name) score within 0.5 points of each other. The recall and the false-alarm rate are therefore the same effect: the pipeline flags or misses a page regardless of the edit.
- The README warns that colour can give a forgery away: pure-greyscale authentic pages are in the dataset, and the forged versions never are. This run did not test greyscale-converted images, so it does not measure that shortcut.
- The pipeline was built for Indian-style ID and government documents with emblems and seals. The AIForge documents are receipts (WildReceipt, CORD, SROIE) and forms (XFUND) in several languages. Module A (emblem verification) has nothing to match on most of these pages.
