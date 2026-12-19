# Data: what was supplied and what was added

## Supplied (unchanged)
`data/starter/orders/` is a byte-for-byte copy of `tasks/orders/` from starter pack version
2026-10-02: `domain.md`, `seed.json` (3 catalog entries, requests R1-R4),
`expected-seed-results.json`, `request.template.json`.

## Added
`data/extra-requests.json` adds R5-R12. They were written by hand in the template's fields
(`id`, `order_ref`, `text`) as short email-style messages. No random generation, so no seed.
The starter skill `skills/generate-assignment-data/SKILL.md` was read and its rules followed
(fixed domain rules, expected results in a separate file, arithmetic checked by code).

| Request | Purpose |
|---|---|
| R5 | bulk discount, the domain.md worked example (10 x CAB-1) |
| R6 | two lines, description match, discount on one line only |
| R7 | product clear, vague quantity ("a few") |
| R8 | quantity clear, product ambiguous between CAB-1 and CAB-2 |
| R9 | reviewer-correction scenario: ambiguous product, reviewer picks CAB-2 |
| R10 | same order reference as R5 but different text |
| R11 | one clear line plus one unknown product |
| R12 | deliberately invalid input (no `text`) to show one bad item does not stop the batch |

## Expected results
`data/expected-results.json` was written by hand from `domain.md` before the application was
run. `scripts/verify_expected.py` re-derives every total with separate arithmetic (Decimal,
ROUND_HALF_UP) and confirms the four seed expectations still agree. The application's own
output is never used as the answer key.

Five reference cases for the minimum demonstration: R1, R2, R3, R4, R9.

## Ambiguities in the supplied rules (recorded, not resolved by inventing policy)
1. **Same order reference, different text (R10).** Rule 4 says the same reference is the same
   order and that an identical request must not create a second draft. It does not say what a
   different request with the same reference means (amendment or mistake). The app creates no
   second draft, keeps the first, and flags the request as a conflicting duplicate for a person.
2. **The same SKU on two lines of one request.** Rule 2 gives the discount "for a line with at
   least 10 items". Two lines of 5 are priced as two lines with no discount. The app does not
   merge lines.
3. **"Unambiguous catalog description."** The rule does not define it. The app accepts a
   description only when every meaningful word of it appears in exactly one product name.
   "USB-C cables" fits two products, so it is ambiguous. This is strict on purpose.
4. **Number words and "dozen".** Quantities are "positive whole numbers of individual items".
   The app reads digits and the words one to twenty. "Dozen" is treated like a container word
   and sent for clarification, since the rules do not define it.
5. **Rounding cannot be shown with the supplied catalog.** Every catalog price makes the 10%
   discount a whole number of cents. Half-up rounding is tested directly on the pricing
   function instead (`tests/test_rules.py`).
6. **A request with one clear line and one unresolved line (R11).** The rules do not say
   whether to draft a partial order. The whole request waits for clarification; the clear line
   is still shown with its price.
