"""Strict checks on what the model sends us. Nothing here knows about prices."""

QUANTITY_UNITS = ("individual_items", "box_or_pack", "unclear")
MAX_LINES = 20


class InvalidModelOutput(Exception):
    pass


def validate_lookup_args(args) -> str:
    if not isinstance(args, dict) or set(args) != {"query"}:
        raise InvalidModelOutput("search_catalog takes exactly one argument: query")
    query = args["query"]
    if not isinstance(query, str) or not query.strip() or len(query) > 200:
        raise InvalidModelOutput("query must be a non-empty string of at most 200 characters")
    return query.strip()


def _optional_str(value, field):
    if value is not None and not isinstance(value, str):
        raise InvalidModelOutput(f"{field} must be a string or null")
    return value


def validate_extraction(payload) -> dict:
    """Return a cleaned copy of the model's extraction or raise InvalidModelOutput."""
    if not isinstance(payload, dict):
        raise InvalidModelOutput("extraction must be an object")
    lines = payload.get("lines")
    if not isinstance(lines, list) or len(lines) > MAX_LINES:
        raise InvalidModelOutput(f"lines must be a list of at most {MAX_LINES} items")

    clean_lines = []
    for index, line in enumerate(lines):
        where = f"lines[{index}]"
        if not isinstance(line, dict):
            raise InvalidModelOutput(f"{where} must be an object")
        for field in ("source_quote", "requested_text"):
            if not isinstance(line.get(field), str) or not line[field].strip():
                raise InvalidModelOutput(f"{where}.{field} must be a non-empty string")
        quantity = line.get("quantity")
        # bool is a subclass of int in Python, so exclude it explicitly.
        if quantity is not None and (isinstance(quantity, bool) or not isinstance(quantity, int)):
            raise InvalidModelOutput(f"{where}.quantity must be a whole number or null")
        if line.get("quantity_unit") not in QUANTITY_UNITS:
            raise InvalidModelOutput(f"{where}.quantity_unit must be one of {QUANTITY_UNITS}")
        clean_lines.append({
            "source_quote": line["source_quote"].strip(),
            "requested_text": line["requested_text"].strip(),
            "sku": _optional_str(line.get("sku"), f"{where}.sku"),
            "quantity": quantity,
            "quantity_text": _optional_str(line.get("quantity_text"), f"{where}.quantity_text"),
            "quantity_unit": line["quantity_unit"],
        })
    return {
        "lines": clean_lines,
        "clarification_draft": _optional_str(payload.get("clarification_draft"), "clarification_draft"),
        "notes": _optional_str(payload.get("notes"), "notes"),
    }
