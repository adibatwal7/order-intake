# Minimum demonstration: check results

- Generated: 2026-12-19T17:33:36+00:00
- Model mode: **REPLAY of saved responses from replay**
- Response provenance seen: replayed:live-recorded
- Expected values: `data/expected-results.json` (hand-written; totals re-derived by `scripts/verify_expected.py`)

| Check | Expected | Observed | Status |
|---|---|---|---|
| 1. Normal request becomes the expected draft (R1) | draft; lines [('CAB-1', 2, 4000)]; total 4000 | ready_for_review; lines [('CAB-1', 2, 4000)]; total 4000 | PASS |
| 2. Unknown product stays unresolved with a clarification draft (R2) | needs-clarification; reasons ['unknown_product']; no SKU; clarification names the product | needs_clarification; reasons ['unknown_product']; SKU [None]; clarification names product: True | PASS |
| 3. Ambiguous quantity is flagged, not guessed (R3) | needs-clarification; reasons ['ambiguous_product', 'ambiguous_quantity']; no quantity; no total | needs_clarification; reasons ['ambiguous_product', 'ambiguous_quantity']; quantity [None]; total None | PASS |
| 4. Duplicate creates no second order; reprocessing changes nothing (R4) | R4 = duplicate of R1; 0 new drafts; draft count unchanged after reprocessing | R4 first run: duplicate; duplicate_of R1; order O1 owned by R1; drafts 9 -> 9; R4 second run: already_processed | PASS |
| 5. Reviewer correction is saved, rechecked and survives a restart (R9) | before: needs-clarification ['ambiguous_product']; after setting line 1 to CAB-2: draft, total 40500, history kept | before: needs_clarification ['ambiguous_product']; after restart: ready_for_review, review state corrected, total 40500, findings 0, history entries 1 | PASS |

## All requests against the answer key

| Request | Expected status | Observed status | Status |
|---|---|---|---|
| R1 | ready_for_review | ready_for_review | PASS |
| R2 | needs_clarification | needs_clarification | PASS |
| R3 | needs_clarification | needs_clarification | PASS |
| R4 | duplicate | duplicate | PASS |
| R5 | ready_for_review | ready_for_review | PASS |
| R6 | ready_for_review | ready_for_review | PASS |
| R7 | needs_clarification | needs_clarification | PASS |
| R8 | needs_clarification | needs_clarification | PASS |
| R9 | ready_for_review | ready_for_review | PASS |
| R10 | duplicate | duplicate | PASS |
| R11 | needs_clarification | needs_clarification | PASS |
| R12 | failed | failed | PASS |

Queue counts at the end: `{"ready_for_review": 4, "needs_clarification": 5, "failed": 1, "duplicate": 2}`; draft orders: 9 (duplicates not counted).

A draft marked ready_for_review passed the automatic checks only. It is not approved until a reviewer approves it.

## Unresolved failures

None.
