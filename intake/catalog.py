"""The local catalog and the one lookup the model is allowed to call.

The lookup is deterministic. It only ever returns catalog entries, and it says
"unique" only when exactly one entry is supported by the query:
  - the query contains a SKU, or
  - every meaningful word of the query appears in exactly one product name.
Anything else is "ambiguous" (several entries fit) or "unknown" (none fit).
"""
import json
import re
from pathlib import Path

STOPWORDS = {
    "the", "a", "an", "of", "our", "your", "some", "please", "individual",
    "unit", "item", "piece", "and", "for", "with",
}


def load_catalog(seed_path: Path) -> list[dict]:
    catalog = json.loads(Path(seed_path).read_text())["catalog"]
    for entry in catalog:
        if not isinstance(entry["unit_cents"], int) or entry["unit_cents"] < 0:
            raise ValueError(f"catalog price for {entry['sku']} must be integer cents")
    return catalog


def words(text: str) -> set[str]:
    """Lower-case words, with lengths like '2 m' / '2 metre' kept as one word '2m'."""
    text = text.lower()
    text = re.sub(r"(\d+)[\s-]*(?:metres|meters|metre|meter|m)\b", r"\1m", text)
    text = re.sub(r"usb[\s-]?c\b", "usbc", text)
    found = set()
    for word in re.findall(r"[a-z0-9]+", text):
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        if word not in STOPWORDS:
            found.add(word)
    return found


def lookup(catalog: list[dict], query: str) -> dict:
    """Search the catalog. Returns status unique / ambiguous / unknown plus candidates."""
    by_sku = [e for e in catalog if re.search(rf"(?<![a-z0-9]){re.escape(e['sku'].lower())}(?![a-z0-9])", query.lower())]
    if by_sku:
        candidates = [dict(e, matched_by="sku") for e in by_sku]
        status = "unique" if len(by_sku) == 1 else "ambiguous"
        return {"query": query, "status": status, "sku": by_sku[0]["sku"] if status == "unique" else None, "candidates": candidates}

    query_words = words(query)
    full, partial = [], []
    for entry in catalog:
        name_words = words(entry["name"])
        if query_words and query_words <= name_words:
            full.append(dict(entry, matched_by="description"))
        elif query_words & name_words:
            partial.append(dict(entry, matched_by="partial description"))

    if len(full) == 1:
        return {"query": query, "status": "unique", "sku": full[0]["sku"], "candidates": full}
    if len(full) > 1:
        return {"query": query, "status": "ambiguous", "sku": None, "candidates": full}
    # No entry contains every word of the query. Two or more partial fits is an
    # ambiguous request; one or none means we do not know the product.
    status = "ambiguous" if len(partial) > 1 else "unknown"
    return {"query": query, "status": status, "sku": None, "candidates": partial}
