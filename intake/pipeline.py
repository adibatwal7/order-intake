"""Batch processing, idempotency, reviewer corrections and the queue summary."""
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from . import llm
from .schema import InvalidModelOutput
from .validation import FAILED, READY, evaluate

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SOURCES = [ROOT / "data/starter/orders/seed.json", ROOT / "data/extra-requests.json"]
EMPTY_RESULT = {"status": FAILED, "lines": [], "findings": [], "total_cents": None, "clarification_draft": None}


def _sha(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


def _same_text(a: str, b: str) -> bool:
    squash = lambda t: re.sub(r"\s+", " ", t).strip().lower()
    return squash(a) == squash(b)


def load_requests(sources=DEFAULT_SOURCES) -> list[dict]:
    """Read every request. Bad files and bad entries become items with an `error`, never exceptions."""
    items = []
    for source in map(Path, sources):
        try:
            entries = json.loads(source.read_text())["requests"]
            if not isinstance(entries, list):
                raise ValueError("'requests' is not a list")
        except (OSError, ValueError, KeyError, TypeError) as error:
            items.append({"id": f"UNREADABLE-{source.name}", "source": source.name, "raw": {"file": source.name}, "error": f"could not read file: {error}"})
            continue
        for index, entry in enumerate(entries):
            item = {"source": source.name, "raw": entry, "error": None}
            ok_id = isinstance(entry, dict) and isinstance(entry.get("id"), str) and entry["id"].strip()
            item["id"] = entry["id"].strip() if ok_id else f"NOID-{source.name}-{index}"
            if not isinstance(entry, dict):
                item["error"] = "entry is not an object"
            else:
                for field in ("id", "order_ref", "text"):
                    if not isinstance(entry.get(field), str) or not entry[field].strip():
                        item["error"] = f"missing or empty field: {field}"
                        break
                item["order_ref"] = entry.get("order_ref") if isinstance(entry.get("order_ref"), str) else None
                item["text"] = entry.get("text") if isinstance(entry.get("text"), str) else None
            items.append(item)
    return items


def process_batch(store, catalog, items, mode="replay", fixtures_dir=ROOT / "replay", simulate=None) -> list[dict]:
    """Process every item. One item failing never stops the others."""
    outcomes = []
    for item in items:
        try:
            outcome = process_request(store, catalog, item, mode, fixtures_dir, (simulate or {}).get(item["id"]))
        except Exception as error:  # last-resort isolation; the cause is recorded, not hidden
            outcome = f"error: {type(error).__name__}: {error}"
        outcomes.append({"id": item["id"], "outcome": outcome})
    return outcomes


def process_request(store, catalog, item, mode, fixtures_dir, simulated_failure=None) -> str:
    sha = _sha(item["raw"])
    existing = store.get_request(item["id"])

    if existing and existing["content_sha"] != sha:
        # Same request ID, different content: keep the original, record the clash separately.
        store.save_request(id=f"{item['id']}~{sha[:8]}", source=item["source"], order_ref=item.get("order_ref"), text=item.get("text"),
                           raw=json.dumps(item["raw"]), content_sha=sha, disposition="failed_input",
                           note=f"request id {item['id']} was already used with different content")
        return "failed_input"

    if item["error"]:
        if not existing:
            store.save_request(id=item["id"], source=item["source"], order_ref=item.get("order_ref"), text=item.get("text"),
                               raw=json.dumps(item["raw"]), content_sha=sha, disposition="failed_input", note=item["error"])
        return "failed_input"

    order = store.get_order(item["order_ref"])
    if existing:
        retry = existing["disposition"] == "order" and order and order["status"] == FAILED and order["request_id"] == item["id"]
        if not retry:
            return "already_processed"  # reprocessing an identical request changes nothing

    if order and order["request_id"] != item["id"]:
        # Domain rule 4: same order reference = same order. No model call, no second draft.
        original = store.get_request(order["request_id"])
        identical = _same_text(original["text"], item["text"])
        disposition = "duplicate" if identical else "duplicate_conflict"
        note = (f"identical to {original['id']}" if identical
                else f"same order reference as {original['id']} but different text; a person must decide which applies")
        store.save_request(id=item["id"], source=item["source"], order_ref=item["order_ref"], text=item["text"], raw=json.dumps(item["raw"]),
                           content_sha=sha, disposition=disposition, duplicate_of=original["id"], note=note)
        store.add_history(item["order_ref"], "system", "duplicate_received", {"request_id": item["id"], "identical": identical})
        return disposition

    store.save_request(id=item["id"], source=item["source"], order_ref=item["order_ref"], text=item["text"], raw=json.dumps(item["raw"]),
                       content_sha=sha, disposition="order")
    run = {"mode": mode, "prompt_sha": llm.prompt_sha(), "lookups": [], "config": {}, "provenance": None}
    try:
        if simulated_failure:
            run["mode"], run["provenance"] = "simulated-failure", "simulated"
            provider = llm.SimulatedFailure(simulated_failure)
        elif mode == "live":
            provider = llm.LiveProvider()
            run["provenance"] = "live-call"
        else:
            fixture = llm.load_fixture(fixtures_dir, item["id"], item["text"])
            provider = llm.ReplayProvider(fixture)
            run["provenance"] = f"replayed:{fixture.get('provenance', 'unlabelled')}"
            run["fixture_prompt_sha"] = fixture.get("prompt_sha")
        run["config"] = provider.describe()
        got = llm.run_extraction(item["text"], catalog, provider)
        if mode == "live" and not simulated_failure:
            run["fixture"] = str(llm.save_fixture(fixtures_dir, item["id"], item["text"], provider, got["responses"]).name)
    except (llm.ModelUnavailable, InvalidModelOutput) as error:
        responses = getattr(error, "responses", [])
        if mode == "live" and not simulated_failure and responses:
            llm.save_fixture(fixtures_dir, item["id"], item["text"], provider, responses)  # keep real responses, even bad ones
        run["lookups"] = getattr(error, "lookups", [])
        code = "model_unavailable" if isinstance(error, llm.ModelUnavailable) else "invalid_model_output"
        store.save_order(item["order_ref"], item["id"], FAILED, "unreviewed", {"lines": []}, EMPTY_RESULT, run, failure=f"{code}: {error}")
        store.add_history(item["order_ref"], "system", "processing_failed", {"reason": code})
        return FAILED

    extraction = got["extraction"]
    run.update(lookups=got["lookups"], model_clarification=extraction["clarification_draft"], model_notes=extraction["notes"])
    proposal = {"lines": [dict(line, sku_source="model", quantity_source="model") for line in extraction["lines"]]}
    result = evaluate(proposal, item["text"], catalog)
    store.save_order(item["order_ref"], item["id"], result["status"], "unreviewed", proposal, result, run)
    store.add_history(item["order_ref"], "system", "draft_created", {"status": result["status"], "total_cents": result["total_cents"], "mode": run["mode"]})
    return result["status"]


# ---------------------------------------------------------------- review

class ReviewError(Exception):
    pass


def correct(store, catalog, order_ref, line_index, sku=None, quantity=None, reviewer="reviewer") -> dict:
    """Apply a reviewer's correction to one line, rerun every check, and save both."""
    order = store.get_order(order_ref)
    if not order:
        raise ReviewError(f"no order {order_ref}")
    lines = order["proposal"]["lines"]
    if not isinstance(line_index, int) or isinstance(line_index, bool) or not 0 <= line_index < len(lines):
        raise ReviewError("no such line")
    if sku is None and quantity is None:
        raise ReviewError("nothing to change")

    before = {"sku": lines[line_index].get("sku"), "quantity": lines[line_index].get("quantity"),
              "status": order["status"], "total_cents": order["result"]["total_cents"]}
    if sku is not None:
        lines[line_index].update(sku=sku, sku_source="reviewer")
    if quantity is not None:
        lines[line_index].update(quantity=quantity, quantity_source="reviewer")

    request = store.get_request(order["request_id"])
    result = evaluate(order["proposal"], request["text"], catalog)
    store.save_order(order_ref, order["request_id"], result["status"], "corrected", order["proposal"], result, order["model_run"])
    after = {"sku": lines[line_index].get("sku"), "quantity": lines[line_index].get("quantity"),
             "status": result["status"], "total_cents": result["total_cents"]}
    store.add_history(order_ref, reviewer, "correction", {"line": line_index, "before": before, "after": after})
    return store.get_order(order_ref)


def approve(store, order_ref, reviewer="reviewer") -> dict:
    order = store.get_order(order_ref)
    if not order:
        raise ReviewError(f"no order {order_ref}")
    if order["status"] != READY:
        raise ReviewError("only a draft that passes every check can be approved")
    store.save_order(order_ref, order["request_id"], order["status"], "approved", order["proposal"], order["result"], order["model_run"])
    store.add_history(order_ref, reviewer, "approved", {"total_cents": order["result"]["total_cents"]})
    return store.get_order(order_ref)


# ---------------------------------------------------------------- queue and summary

IMPROVEMENTS = {
    "ambiguous_product": "Ask customers to give the SKU. Requests that named only a product family (for example 'USB-C cables') could not be matched to one catalog entry.",
    "ambiguous_quantity": "Ask customers for a count of individual items. Requests in boxes or vague amounts cannot be priced because the catalog has no pack sizes.",
    "unknown_product": "Send customers the current catalog with the order form. Some requested products are not in it.",
}


def queue(store) -> list[dict]:
    """One row per incoming request, with the status a member of staff should act on."""
    orders = {o["request_id"]: o for o in store.list_orders()}
    rows = []
    for request in store.list_requests():
        order = orders.get(request["id"])
        if request["disposition"] == "order" and order:
            status, reasons = order["status"], sorted({f["code"] for f in order["result"]["findings"]})
            if order["failure"]:
                reasons = [order["failure"].split(":")[0]]
            rows.append({"request_id": request["id"], "order_ref": request["order_ref"], "status": status, "review_state": order["review_state"],
                         "reasons": reasons, "total_cents": order["result"]["total_cents"], "model_mode": order["model_run"]["mode"],
                         "provenance": order["model_run"].get("provenance")})
        elif request["disposition"] in ("duplicate", "duplicate_conflict"):
            rows.append({"request_id": request["id"], "order_ref": request["order_ref"], "status": "duplicate", "review_state": None,
                         "reasons": [request["disposition"]], "duplicate_of": request["duplicate_of"], "note": request["note"]})
        else:
            rows.append({"request_id": request["id"], "order_ref": request["order_ref"], "status": FAILED, "review_state": None,
                         "reasons": ["unusable_input"], "note": request["note"]})
    return rows


def summary(store) -> dict:
    rows = queue(store)
    counts = Counter(row["status"] for row in rows)
    reasons = Counter(reason for row in rows if row["status"] != "duplicate" for reason in row["reasons"])
    examples = {}
    for row in rows:
        for reason in row["reasons"]:
            examples.setdefault(reason, []).append(row["request_id"])
    drafts = [o for o in store.list_orders() if o["status"] != FAILED]
    top = next((code for code, _ in reasons.most_common() if code in IMPROVEMENTS), None)
    return {
        "requests_received": len(rows),
        "counts": {status: counts.get(status, 0) for status in (READY, "needs_clarification", FAILED, "duplicate")},
        "draft_orders": len(drafts),  # duplicates never add to this
        "duplicates": [{"request_id": r["request_id"], "duplicate_of": r["duplicate_of"], "kind": r["reasons"][0]} for r in rows if r["status"] == "duplicate"],
        "exception_reasons": dict(reasons.most_common()),
        "review": {
            "structurally_valid_not_yet_reviewed": sum(1 for o in drafts if o["status"] == READY and o["review_state"] == "unreviewed"),
            "valid_after_reviewer_correction": sum(1 for o in drafts if o["status"] == READY and o["review_state"] == "corrected"),
            "approved_by_reviewer": sum(1 for o in drafts if o["review_state"] == "approved"),
        },
        "suggested_improvement": {"reason": top, "text": IMPROVEMENTS[top], "example_requests": examples[top]} if top else None,
    }
