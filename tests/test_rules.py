"""Pricing, catalog lookup, schema and validation. No model involved."""
import unittest
from pathlib import Path

from intake.catalog import load_catalog, lookup
from intake.pricing import bulk_discount_cents, price_line
from intake.schema import InvalidModelOutput, validate_extraction, validate_lookup_args
from intake.validation import NEEDS_CLARIFICATION, READY, evaluate, quantity_candidates

ROOT = Path(__file__).resolve().parent.parent
CATALOG = load_catalog(ROOT / "data/starter/orders/seed.json")


def line(quote, requested, sku, quantity, quantity_text, unit="individual_items"):
    return {"source_quote": quote, "requested_text": requested, "sku": sku, "quantity": quantity, "quantity_text": quantity_text,
            "quantity_unit": unit, "sku_source": "model", "quantity_source": "model"}


def codes(result):
    return sorted({f["code"] for f in result["findings"]})


class Pricing(unittest.TestCase):
    def test_worked_examples_from_domain_md(self):
        self.assertEqual(price_line(2, 2000)["line_total_cents"], 4000)
        self.assertEqual(price_line(10, 2000), {"unit_cents": 2000, "subtotal_cents": 20000, "discount_cents": 2000, "line_total_cents": 18000})

    def test_discount_starts_at_ten_items(self):
        self.assertEqual(price_line(9, 2000)["discount_cents"], 0)
        self.assertEqual(price_line(10, 2000)["discount_cents"], 2000)

    def test_discount_rounds_half_up(self):
        # The supplied catalog never produces a fraction of a cent, so test the rule directly.
        self.assertEqual(bulk_discount_cents(4), 0)    # 0.4
        self.assertEqual(bulk_discount_cents(5), 1)    # 0.5 rounds up
        self.assertEqual(bulk_discount_cents(14), 1)   # 1.4
        self.assertEqual(bulk_discount_cents(15), 2)   # 1.5 rounds up
        self.assertEqual(bulk_discount_cents(25), 3)   # 2.5 rounds up (banker's rounding would give 2)


class Lookup(unittest.TestCase):
    def test_sku_and_description(self):
        self.assertEqual(lookup(CATALOG, "cab-1 cables")["sku"], "CAB-1")
        self.assertEqual(lookup(CATALOG, "2 m USB-C cables")["sku"], "CAB-2")
        self.assertEqual(lookup(CATALOG, "USB hubs")["sku"], "HUB-1")

    def test_ambiguous_and_unknown(self):
        self.assertEqual(lookup(CATALOG, "USB-C cables")["status"], "ambiguous")
        self.assertEqual(lookup(CATALOG, "the usual cable")["status"], "ambiguous")
        self.assertEqual(lookup(CATALOG, "Moon adapter")["status"], "unknown")
        self.assertEqual(lookup(CATALOG, "USB adapter")["status"], "unknown")  # must not become the USB hub

    def test_quantity_digit_is_not_a_cable_length(self):
        self.assertEqual(lookup(CATALOG, "2 USB-C cables")["status"], "ambiguous")

    def test_sku_must_match_whole(self):
        self.assertEqual(lookup(CATALOG, "CAB-10")["status"], "unknown")


class Schema(unittest.TestCase):
    def test_rejects_bad_shapes(self):
        for bad in ("text", {}, {"lines": "x"}, {"lines": [{}]},
                    {"lines": [line("a", "b", None, True, "1")]},
                    {"lines": [line("a", "b", None, 1.5, "1")]},
                    {"lines": [dict(line("a", "b", None, 1, "1"), quantity_unit="crate")]}):
            with self.assertRaises(InvalidModelOutput):
                validate_extraction(bad)

    def test_lookup_arguments(self):
        self.assertEqual(validate_lookup_args({"query": " hub "}), "hub")
        for bad in ({}, {"query": ""}, {"query": 5}, {"query": "x", "sql": "drop"}, {"query": "x" * 201}):
            with self.assertRaises(InvalidModelOutput):
                validate_lookup_args(bad)


class Validation(unittest.TestCase):
    def test_normal_line_is_priced_in_code(self):
        result = evaluate({"lines": [line("2 individual CAB-1 cables", "CAB-1 cables", "CAB-1", 2, "2")]}, "Please send 2 individual CAB-1 cables.", CATALOG)
        self.assertEqual((result["status"], result["total_cents"]), (READY, 4000))

    def test_model_cannot_map_unknown_product_to_catalog_item(self):
        result = evaluate({"lines": [line("one Moon adapter", "Moon adapter", "HUB-1", 1, "one")]}, "Please send one Moon adapter.", CATALOG)
        self.assertEqual(result["status"], NEEDS_CLARIFICATION)
        self.assertEqual(codes(result), ["unknown_product"])
        self.assertIsNone(result["lines"][0]["resolved_sku"])

    def test_model_cannot_pick_one_of_two_cables(self):
        result = evaluate({"lines": [line("5 USB-C cables", "USB-C cables", "CAB-1", 5, "5")]}, "5 USB-C cables please.", CATALOG)
        self.assertEqual(codes(result), ["ambiguous_product"])

    def test_model_cannot_guess_box_size(self):
        text = "Send two boxes of the usual cable."
        guessed = line("two boxes of the usual cable", "the usual cable", None, 24, "two", "individual_items")
        result = evaluate({"lines": [guessed]}, text, CATALOG)
        self.assertEqual(codes(result), ["ambiguous_product", "ambiguous_quantity"])
        self.assertIsNone(result["total_cents"])

    def test_vague_or_mismatched_quantity(self):
        self.assertEqual(codes(evaluate({"lines": [line("a few HUB-1 hubs", "HUB-1 hubs", "HUB-1", 3, "a few")]}, "send a few HUB-1 hubs", CATALOG)), ["ambiguous_quantity"])
        self.assertEqual(codes(evaluate({"lines": [line("2 HUB-1", "HUB-1", "HUB-1", 20, "2")]}, "send 2 HUB-1", CATALOG)), ["ambiguous_quantity"])

    def test_quote_must_come_from_the_request(self):
        result = evaluate({"lines": [line("50 HUB-1", "HUB-1", "HUB-1", 50, "50")]}, "Please send 2 HUB-1.", CATALOG)
        self.assertIn("ungrounded_quote", codes(result))

    def test_no_lines(self):
        self.assertEqual(codes(evaluate({"lines": []}, "hello", CATALOG)), ["no_order_lines"])

    def test_code_reads_the_quantity_itself(self):
        self.assertEqual(quantity_candidates("12 of the 2 m USB-C cables"), [12])  # the cable length is not a quantity
        self.assertEqual(quantity_candidates("2 HUB-1"), [2])                      # nor is the digit in a SKU
        self.assertEqual(quantity_candidates("one Moon adapter"), [1])
        self.assertEqual(quantity_candidates("a few HUB-1 hubs"), [])
        self.assertEqual(quantity_candidates("3 or 4 hubs"), [3, 4])
        self.assertIsNone(quantity_candidates("2.5 hubs"))

    def test_model_misreading_the_quantity_is_caught(self):
        # Found in review: "2" (the length) and "1" (inside "12") used to pass.
        text = "We need 12 of the 2 m USB-C cables."
        for wrong, wrong_text in ((2, "2"), (1, "1")):
            result = evaluate({"lines": [line("12 of the 2 m USB-C cables", "2 m USB-C cables", "CAB-2", wrong, wrong_text)]}, text, CATALOG)
            self.assertEqual(codes(result), ["ambiguous_quantity"], wrong)
        right = evaluate({"lines": [line("12 of the 2 m USB-C cables", "2 m USB-C cables", "CAB-2", 12, "12")]}, text, CATALOG)
        self.assertEqual(right["total_cents"], 32400)

    def test_clarification_mentions_each_problem(self):
        result = evaluate({"lines": [line("two boxes of the usual cable", "the usual cable", None, None, "two", "box_or_pack")]}, "Send two boxes of the usual cable.", CATALOG)
        self.assertIn("CAB-1", result["clarification_draft"])
        self.assertIn("individual items", result["clarification_draft"])


if __name__ == "__main__":
    unittest.main()
