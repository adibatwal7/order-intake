"""Run the five minimum-demonstration checks and write reports/check-results.md.

By default this replays the real model responses saved under replay/ (no API
key). Expected values come from data/expected-results.json, which was written
by hand and is verified separately by scripts/verify_expected.py.

  python scripts/run_checks.py                 # replay saved real responses
  python scripts/run_checks.py --live          # call the model again and re-record
  python scripts/run_checks.py --fixtures tests/simulated_responses   # hand-written test doubles (labelled)
"""
import argparse
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from intake.__main__ import load_env  # noqa: E402
from intake.catalog import load_catalog  # noqa: E402
from intake.pipeline import correct, load_requests, process_batch, queue, summary  # noqa: E402
from intake.store import Store  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument("--live", action="store_true")
parser.add_argument("--fixtures", default=str(ROOT / "replay"))
parser.add_argument("--out", default=str(ROOT / "reports" / "check-results.md"))
args = parser.parse_args()
load_env()

expected = {c["id"]: c for c in json.loads((ROOT / "data/expected-results.json").read_text())["cases"]}
catalog = load_catalog(ROOT / "data/starter/orders/seed.json")
mode = "live" if args.live else "replay"
rows = []
if mode == "replay" and not list(Path(args.fixtures).glob("*.json")):
    sys.exit(f"No saved model responses in {args.fixtures}. Record them once with:  python scripts/run_checks.py --live")


def record(check, expected_text, observed_text, passed):
    rows.append((check, expected_text, observed_text, "PASS" if passed else "FAIL"))


def lines_of(order):
    return [(l["resolved_sku"], l["resolved_quantity"], l["pricing"]["line_total_cents"] if l["pricing"] else None) for l in order["result"]["lines"]]


def reasons_of(order):
    return sorted({f["code"] for f in order["result"]["findings"]}) or ([order["failure"]] if order["failure"] else [])


with tempfile.TemporaryDirectory() as tmp:
    db = Path(tmp) / "checks.sqlite"
    store = Store(db)
    first = {o["id"]: o["outcome"] for o in process_batch(store, catalog, load_requests(), mode, Path(args.fixtures))}

    # 1. normal request
    want, order = expected["R1"], store.get_order("O1")
    want_lines = [(l["sku"], l["quantity"], l["line_total_cents"]) for l in want["lines"]]
    record("1. Normal request becomes the expected draft (R1)",
           f"draft; lines {want_lines}; total {want['total_cents']}",
           f"{order['status']}; lines {lines_of(order)}; total {order['result']['total_cents']}",
           order["status"] == "ready_for_review" and lines_of(order) == want_lines and order["result"]["total_cents"] == want["total_cents"])

    # 2. unknown product
    order = store.get_order("O2")
    has_draft = bool(order["result"]["clarification_draft"]) and "Moon adapter" in (order["result"]["clarification_draft"] or "")
    record("2. Unknown product stays unresolved with a clarification draft (R2)",
           f"needs-clarification; reasons {expected['R2']['reasons']}; no SKU; clarification names the product",
           f"{order['status']}; reasons {reasons_of(order)}; SKU {[l['resolved_sku'] for l in order['result']['lines']]}; clarification names product: {has_draft}",
           order["status"] == "needs_clarification" and reasons_of(order) == expected["R2"]["reasons"]
           and all(l["resolved_sku"] is None for l in order["result"]["lines"]) and has_draft)

    # 3. ambiguous quantity
    order = store.get_order("O3")
    record("3. Ambiguous quantity is flagged, not guessed (R3)",
           f"needs-clarification; reasons {expected['R3']['reasons']}; no quantity; no total",
           f"{order['status']}; reasons {reasons_of(order)}; quantity {[l['resolved_quantity'] for l in order['result']['lines']]}; total {order['result']['total_cents']}",
           order["status"] == "needs_clarification" and reasons_of(order) == expected["R3"]["reasons"]
           and all(l["resolved_quantity"] is None for l in order["result"]["lines"]) and order["result"]["total_cents"] is None)

    # 4. duplicate, then reprocess the whole batch
    drafts_before = summary(store)["draft_orders"]
    second = {o["id"]: o["outcome"] for o in process_batch(store, catalog, load_requests(), "replay", Path(args.fixtures))}
    drafts_after = summary(store)["draft_orders"]
    o1_owner = store.get_order("O1")["request_id"]
    record("4. Duplicate creates no second order; reprocessing changes nothing (R4)",
           "R4 = duplicate of R1; 0 new drafts; draft count unchanged after reprocessing",
           f"R4 first run: {first['R4']}; duplicate_of {store.get_request('R4')['duplicate_of']}; order O1 owned by {o1_owner}; drafts {drafts_before} -> {drafts_after}; R4 second run: {second['R4']}",
           first["R4"] == "duplicate" and store.get_request("R4")["duplicate_of"] == "R1" and o1_owner == "R1"
           and drafts_before == drafts_after == len(store.list_orders()) and second["R4"] == "already_processed")

    # 5. reviewer correction, then restart (close and reopen the database file)
    before = store.get_order("O9")
    fix = expected["R9"]["after_reviewer_correction"]
    try:
        correct(store, catalog, "O9", fix["correction"]["line"], sku=fix["correction"]["sku"])
    except Exception as error:  # report it as a failed check instead of crashing the report
        print(f"correction could not be applied: {error}", file=sys.stderr)
    store.close()
    store = Store(db)
    after = store.get_order("O9")
    change = [h for h in store.get_history("O9") if h["action"] == "correction"]
    record("5. Reviewer correction is saved, rechecked and survives a restart (R9)",
           f"before: needs-clarification {expected['R9']['reasons']}; after setting line 1 to {fix['correction']['sku']}: draft, total {fix['total_cents']}, history kept",
           f"before: {before['status']} {reasons_of(before)}; after restart: {after['status']}, review state {after['review_state']}, total {after['result']['total_cents']}, findings {len(after['result']['findings'])}, history entries {len(change)}",
           before["status"] == "needs_clarification" and after["status"] == "ready_for_review" and after["review_state"] == "corrected"
           and after["result"]["total_cents"] == fix["total_cents"] and len(change) == 1)

    all_rows = queue(store)
    provenance = sorted({r["provenance"] for r in all_rows if r.get("provenance")})
    counts = summary(store)
    extra = []
    for request_id, want in expected.items():
        row = next((r for r in all_rows if r["request_id"] == request_id), None)
        want_status = {"draft": "ready_for_review", "needs-clarification": "needs_clarification", "duplicate": "duplicate", "failed": "failed"}[want["outcome"]]
        if request_id == "R9":
            want_status = "ready_for_review"  # after the correction in check 5
        got = row["status"] if row else "missing"
        extra.append((request_id, want_status, got, "PASS" if got == want_status else "FAIL"))
    store.close()

label = {"live": "NEW LIVE MODEL CALLS (responses saved to replay/)"}.get(mode, f"REPLAY of saved responses from {Path(args.fixtures).relative_to(ROOT) if Path(args.fixtures).is_relative_to(ROOT) else args.fixtures}")
out = [
    "# Minimum demonstration: check results", "",
    f"- Generated: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
    f"- Model mode: **{label}**",
    f"- Response provenance seen: {', '.join(provenance) or 'none'}",
    "- Expected values: `data/expected-results.json` (hand-written; totals re-derived by `scripts/verify_expected.py`)", "",
    "| Check | Expected | Observed | Status |", "|---|---|---|---|",
]
out += [f"| {c} | {e} | {o} | {s} |" for c, e, o, s in rows]
out += ["", "## All requests against the answer key", "", "| Request | Expected status | Observed status | Status |", "|---|---|---|---|"]
out += [f"| {a} | {b} | {c} | {d} |" for a, b, c, d in extra]
out += ["", f"Queue counts at the end: `{json.dumps(counts['counts'])}`; draft orders: {counts['draft_orders']} (duplicates not counted).", "",
        "A draft marked ready_for_review passed the automatic checks only. It is not approved until a reviewer approves it.", ""]
failed = [r for r in rows if r[3] == "FAIL"] + [r for r in extra if r[3] == "FAIL"]
out += ["## Unresolved failures", "", "None." if not failed else "\n".join(f"- {r[0]}: expected {r[1]}, observed {r[2]}" for r in failed), ""]
Path(args.out).parent.mkdir(exist_ok=True)
Path(args.out).write_text("\n".join(out))
print("\n".join(out))
sys.exit(1 if failed else 0)
