"""Re-derive every expected total in data/expected-results.json.

This deliberately does NOT import the application. It uses Decimal with
ROUND_HALF_UP, while the application uses integer arithmetic, so the two
implementations check each other.

Run: python scripts/verify_expected.py
"""
import json
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
catalog = {c["sku"]: c["unit_cents"] for c in json.loads((ROOT / "data/starter/orders/seed.json").read_text())["catalog"]}
expected = json.loads((ROOT / "data/expected-results.json").read_text())


def line_total(sku: str, quantity: int) -> int:
    subtotal = Decimal(catalog[sku]) * quantity
    discount = Decimal(0)
    if quantity >= 10:
        discount = (subtotal * Decimal("0.10")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(subtotal - discount)


def check(case_id: str, block: dict) -> list[str]:
    problems = []
    total = 0
    for line in block["lines"]:
        got = line_total(line["sku"], line["quantity"])
        total += got
        if got != line["line_total_cents"]:
            problems.append(f"{case_id}: {line['sku']} x {line['quantity']} should be {got}, file says {line['line_total_cents']}")
    if total != block["total_cents"]:
        problems.append(f"{case_id}: total should be {total}, file says {block['total_cents']}")
    return problems


problems, checked = [], 0
for case in expected["cases"]:
    for block in (case, case.get("after_reviewer_correction")):
        if block and "lines" in block:
            problems += check(case["id"], block)
            checked += 1

# The starter's own expected results must still agree with ours for the seed rows.
seed = {r["id"]: r for r in json.loads((ROOT / "data/starter/orders/expected-seed-results.json").read_text())}
ours = {c["id"]: c for c in expected["cases"]}
for rid, row in seed.items():
    if row["outcome"] != ours[rid]["outcome"]:
        problems.append(f"{rid}: seed outcome {row['outcome']} differs from ours {ours[rid]['outcome']}")
    if "total_cents" in row and row["total_cents"] != ours[rid]["total_cents"]:
        problems.append(f"{rid}: seed total differs")

if problems:
    print("\n".join(problems))
    sys.exit(1)
print(f"OK: {checked} priced expectations re-derived; 4 seed expectations agree.")
