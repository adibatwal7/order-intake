"""Write hand-written model responses used ONLY by the unit tests.

These are test doubles, labelled "simulated-handwritten". They are not real
model output and are never used by `--replay`, which reads replay/ instead.
Run: python tests/make_simulated_responses.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from intake import llm  # noqa: E402
from intake.pipeline import load_requests  # noqa: E402

OUT = ROOT / "tests" / "simulated_responses"


def line(quote, requested, sku, quantity, quantity_text, unit="individual_items"):
    return {"source_quote": quote, "requested_text": requested, "sku": sku, "quantity": quantity, "quantity_text": quantity_text, "quantity_unit": unit}


# request id -> (catalog queries the pretend model makes, the extraction it submits)
SCRIPTS = {
    "R1": (["CAB-1 cables"], {"lines": [line("2 individual CAB-1 cables", "CAB-1 cables", "CAB-1", 2, "2")]}),
    "R2": (["Moon adapter"], {"lines": [line("one Moon adapter", "Moon adapter", None, 1, "one")],
                              "clarification_draft": "We could not find a Moon adapter in our catalog. Which product do you need?"}),
    "R3": (["the usual cable"], {"lines": [line("two boxes of the usual cable", "the usual cable", None, None, "two", "box_or_pack")],
                                 "clarification_draft": "Which cable do you need, and how many individual cables?"}),
    "R5": (["CAB-1 cables"], {"lines": [line("10 CAB-1 cables", "CAB-1 cables", "CAB-1", 10, "10")]}),
    "R6": (["USB hubs", "2 m USB-C cables"], {"lines": [line("3 USB hubs", "USB hubs", "HUB-1", 3, "3"),
                                                        line("12 of the 2 m USB-C cables", "2 m USB-C cables", "CAB-2", 12, "12")]}),
    "R7": (["HUB-1 hubs"], {"lines": [line("a few HUB-1 hubs", "HUB-1 hubs", "HUB-1", None, "a few", "unclear")]}),
    "R8": (["USB-C cables"], {"lines": [line("5 USB-C cables", "USB-C cables", None, 5, "5")]}),
    "R9": (["USB-C cables"], {"lines": [line("15 USB-C cables", "USB-C cables", None, 15, "15")]}),
    "R11": (["HUB-1", "Moon adapter"], {"lines": [line("2 HUB-1", "HUB-1", "HUB-1", 2, "2"),
                                                  line("one Moon adapter", "Moon adapter", None, 1, "one")]}),
}

texts = {item["id"]: item.get("text") for item in load_requests()}
OUT.mkdir(exist_ok=True)
for request_id, (queries, extraction) in SCRIPTS.items():
    responses = [{"text": "", "tool_calls": [{"id": f"sim-{i}", "name": "search_catalog", "input": {"query": q}}], "raw": {"simulated": True}}
                 for i, q in enumerate(queries)]
    responses.append({"text": "", "tool_calls": [{"id": "sim-submit", "name": "submit_extraction", "input": extraction}], "raw": {"simulated": True}})
    (OUT / f"{request_id}.json").write_text(json.dumps({
        "request_id": request_id, "provenance": "simulated-handwritten", "recorded_at": None,
        "model_config": {"provider": "none", "model": "hand-written test double"},
        "prompt_sha": llm.prompt_sha(), "request_sha": llm.text_sha(texts[request_id]), "responses": responses}, indent=2))
print(f"wrote {len(SCRIPTS)} simulated responses to {OUT}")
