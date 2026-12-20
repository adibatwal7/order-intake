# Walkthrough (about 4 minutes)

## 1. What it is (30 seconds)
Customer emails come in. A model reads each one and looks products up in the catalog. Code
checks and prices the result. Clear orders become drafts for review; unclear ones get a
clarification draft. Run `python3 -m intake process` then `python3 -m intake serve`.

## 2. The queue (60 seconds)
- Open R1: the original request beside the proposed order, the catalog entry that supports
  it, and the price worked out in code (2 x $20.00 = $40.00).
- Open R6: two lines; the 10% discount applies only to the line of 12.
- Filter to "Needs clarification". Open R3: "two boxes of the usual cable". Two findings:
  the product fits two cables and a box has no item count. The clarification draft asks for
  the SKU and the number of individual items.
- Open R2: "Moon adapter" is not mapped to anything.

## 3. Why the model is not trusted (60 seconds)
The model proposes; the code decides. The code repeats the catalog lookup and reads the
quantity from the quoted text itself. If the model and the code disagree, the line stays
unresolved. Show `tests/test_rules.py`: a model that maps "Moon adapter" to the USB hub, or
guesses 24 for "two boxes", is caught. The one bug found in review is here too: a misread of
"12 of the 2 m cables" as quantity 2 used to pass; now the code derives the quantity.

## 4. Duplicates and corrections (60 seconds)
- R4 has the same order reference and text as R1: marked duplicate, no model call, no second
  draft. Run `python3 -m intake process` again: every request says `already_processed`.
- R10 reuses R5's reference with different text: flagged as a conflicting duplicate. The
  rules do not say which version wins, so a person decides.
- Open R9 (15 USB-C cables, ambiguous). Choose CAB-2, "Save and recheck": the draft becomes
  ready, $405.00 (15 x $30.00 less 10%). The history shows before and after. Stop and
  restart the server: the correction is still there. "Approve draft" is a separate step.

## 5. Results and limits (30 seconds)
`reports/check-results.md` lists expected against observed for the five required checks and
all twelve requests, and says whether the responses were live, replayed or simulated.
Limits: twelve fictional requests; strict word matching; reviewers cannot add lines. The
intake improvement the data supports: ask customers for a SKU and a count of individual items.
