"""Domain checks and pricing for a proposed order. The model is never trusted here.

evaluate() is the single place that decides whether a proposal is a usable draft.
It runs after the model's extraction and again after every reviewer correction.
"""
import re

from .catalog import lookup
from .pricing import price_line

READY = "ready_for_review"
NEEDS_CLARIFICATION = "needs_clarification"
FAILED = "failed"

NUMBER_WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
# Rule 1: never infer how many items a container holds.
CONTAINER_WORDS = re.compile(r"\b(box|boxes|case|cases|pack|packs|carton|cartons|pallet|pallets|crate|crates|bundle|bundles|dozen|dozens)\b", re.I)

REASON_TEXT = {
    "unknown_product": "unknown product",
    "ambiguous_product": "ambiguous product",
    "product_mismatch": "model and catalog lookup disagree on the product",
    "ambiguous_quantity": "ambiguous quantity",
    "invalid_quantity": "quantity is not a positive whole number",
    "ungrounded_quote": "quoted text is not in the request",
    "no_order_lines": "no order lines found",
}


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def quantity_candidates(quote: str):
    """Every standalone quantity stated in a quote, worked out without the model.

    SKUs ("CAB-1") and lengths ("2 m") are removed first so their digits are not
    read as quantities. Returns None when a number is not a whole number.
    """
    text = quote.lower()
    text = re.sub(r"\b[a-z]+-\d+\b", " ", text)                                   # SKU-like codes
    text = re.sub(r"\b\d+[\s-]*(?:metres|meters|metre|meter|m)\b", " ", text)     # lengths
    if re.search(r"\d[.,]\d", text):
        return None
    found = [int(n) for n in re.findall(r"\b\d{1,6}\b", text)]
    found += [NUMBER_WORDS[w] for w in re.findall(r"\b[a-z]+\b", text) if w in NUMBER_WORDS]
    return found


def _check_product(line, catalog, findings, index):
    skus = {entry["sku"]: entry for entry in catalog}
    if line.get("sku_source") == "reviewer":
        if line.get("sku") not in skus:
            findings.append(_finding(index, "unknown_product", f"Reviewer SKU {line.get('sku')!r} is not in the catalog."))
            return None, []
        return line["sku"], [dict(skus[line["sku"]], matched_by="reviewer")]

    found = lookup(catalog, line["requested_text"])
    if found["status"] == "unknown":
        findings.append(_finding(index, "unknown_product", f"'{line['requested_text']}' does not match any catalog product."))
    elif found["status"] == "ambiguous":
        names = ", ".join(f"{c['sku']} ({c['name']})" for c in found["candidates"])
        findings.append(_finding(index, "ambiguous_product", f"'{line['requested_text']}' could be: {names}."))
    elif line.get("sku") != found["sku"]:
        findings.append(_finding(index, "product_mismatch", f"Model proposed {line.get('sku')!r}; catalog lookup supports {found['sku']!r}."))
    else:
        return found["sku"], found["candidates"]
    return None, found["candidates"]


def _check_quantity(line, findings, index):
    quantity = line.get("quantity")
    if line.get("quantity_source") == "reviewer":
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
            findings.append(_finding(index, "invalid_quantity", "Reviewer quantity must be a positive whole number."))
            return None
        return quantity

    quote = line["source_quote"]
    if line["quantity_unit"] != "individual_items" or CONTAINER_WORDS.search(quote):
        findings.append(_finding(index, "ambiguous_quantity", f"'{quote}' gives a container or unclear unit; item count is not stated."))
        return None
    # The code reads the quantity from the quote itself; the model's number must agree.
    stated = quantity_candidates(quote)
    if quantity is None or stated is None or len(stated) != 1 or stated[0] != quantity:
        findings.append(_finding(index, "ambiguous_quantity", f"No single clear whole-number quantity in '{quote}'."))
        return None
    if quantity <= 0:
        findings.append(_finding(index, "invalid_quantity", "Quantity must be a positive whole number."))
        return None
    return quantity


def _finding(index, code, detail):
    return {"line": index, "code": code, "reason": REASON_TEXT[code], "detail": detail}


def evaluate(proposal: dict, request_text: str, catalog: list[dict]) -> dict:
    """Check every line, price what is resolved, and decide the status."""
    findings, lines = [], []
    if not proposal["lines"]:
        findings.append(_finding(None, "no_order_lines", "The request does not contain an order line we could read."))

    for index, line in enumerate(proposal["lines"]):
        if _squash(line["source_quote"]) not in _squash(request_text):
            findings.append(_finding(index, "ungrounded_quote", f"'{line['source_quote']}' does not appear in the request."))
        sku, evidence = _check_product(line, catalog, findings, index)
        quantity = _check_quantity(line, findings, index)
        checked = dict(line, resolved_sku=sku, resolved_quantity=quantity, catalog_evidence=evidence, pricing=None)
        if sku is not None and quantity is not None:
            unit_cents = next(e["unit_cents"] for e in catalog if e["sku"] == sku)
            checked["pricing"] = price_line(quantity, unit_cents)
        lines.append(checked)

    status = NEEDS_CLARIFICATION if findings else READY
    total = sum(l["pricing"]["line_total_cents"] for l in lines) if status == READY else None
    return {
        "status": status,
        "lines": lines,
        "findings": findings,
        "total_cents": total,
        "clarification_draft": draft_clarification(findings) if findings else None,
    }


def draft_clarification(findings: list[dict]) -> str:
    """A plain clarification email built only from the checked findings."""
    asks = []
    for f in findings:
        if f["code"] in ("unknown_product", "ambiguous_product", "product_mismatch"):
            asks.append(f"{f['detail']} Please send the SKU from our catalog.")
        elif f["code"] in ("ambiguous_quantity", "invalid_quantity"):
            asks.append(f"{f['detail']} Please give the number of individual items.")
        else:
            asks.append(f["detail"] + " Please restate this part of the order.")
    bullet_list = "\n".join(f"- {a}" for a in dict.fromkeys(asks))
    return ("Hello,\n\nThank you for your order. Before we can prepare it we need to confirm:\n"
            f"{bullet_list}\n\nNothing has been ordered yet.\n\nThank you")
