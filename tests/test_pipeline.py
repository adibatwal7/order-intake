"""End-to-end pipeline tests using hand-written (simulated) model responses.

These prove the application logic. They say nothing about a real model's
accuracy; scripts/run_checks.py does that against responses recorded live.
"""
import json
import tempfile
import unittest
from pathlib import Path

from intake import llm
from intake.catalog import load_catalog
from intake.pipeline import ReviewError, approve, correct, load_requests, process_batch, queue, summary
from intake.store import Store

ROOT = Path(__file__).resolve().parent.parent
CATALOG = load_catalog(ROOT / "data/starter/orders/seed.json")
SIMULATED = ROOT / "tests" / "simulated_responses"
EXPECTED = {c["id"]: c for c in json.loads((ROOT / "data/expected-results.json").read_text())["cases"]}


class PipelineCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "t.sqlite"
        self.store = Store(self.db_path)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(lambda: self.store.close())

    def run_batch(self, **kwargs):
        return {o["id"]: o["outcome"] for o in process_batch(self.store, CATALOG, load_requests(), "replay", SIMULATED, **kwargs)}

    def restart(self):
        self.store.close()
        self.store = Store(self.db_path)


class MinimumDemonstration(PipelineCase):
    def test_1_normal_request_matches_reference(self):
        self.run_batch()
        for request_id, order_ref in (("R1", "O1"), ("R5", "O5"), ("R6", "O6")):
            order = self.store.get_order(order_ref)
            want = EXPECTED[request_id]
            self.assertEqual(order["status"], "ready_for_review")
            self.assertEqual(order["result"]["total_cents"], want["total_cents"])
            got = [(l["resolved_sku"], l["resolved_quantity"], l["pricing"]["line_total_cents"]) for l in order["result"]["lines"]]
            self.assertEqual(got, [(l["sku"], l["quantity"], l["line_total_cents"]) for l in want["lines"]])

    def test_2_unknown_product_stays_unresolved_with_clarification(self):
        self.run_batch()
        order = self.store.get_order("O2")
        self.assertEqual(order["status"], "needs_clarification")
        self.assertEqual([f["code"] for f in order["result"]["findings"]], EXPECTED["R2"]["reasons"])
        self.assertIsNone(order["result"]["lines"][0]["resolved_sku"])
        self.assertIn("Moon adapter", order["result"]["clarification_draft"])

    def test_3_ambiguous_quantity_is_flagged_not_guessed(self):
        self.run_batch()
        order = self.store.get_order("O3")
        self.assertEqual(order["status"], "needs_clarification")
        self.assertEqual(sorted(f["code"] for f in order["result"]["findings"]), EXPECTED["R3"]["reasons"])
        self.assertIsNone(order["result"]["lines"][0]["resolved_quantity"])
        self.assertIsNone(order["result"]["total_cents"])

    def test_4_duplicate_creates_no_second_order(self):
        first = self.run_batch()
        drafts_after_first = summary(self.store)["draft_orders"]
        self.assertEqual(first["R4"], "duplicate")
        self.assertEqual(self.store.get_request("R4")["duplicate_of"], "R1")
        self.assertEqual(self.store.get_order("O1")["request_id"], "R1")
        second = self.run_batch()  # reprocess the whole batch
        self.assertEqual(second["R4"], "already_processed")
        self.assertEqual(summary(self.store)["draft_orders"], drafts_after_first)
        self.assertEqual(len(self.store.list_orders()), drafts_after_first)
        self.assertEqual(summary(self.store)["counts"]["duplicate"], 2)

    def test_5_reviewer_correction_is_rechecked_and_survives_restart(self):
        self.run_batch()
        self.assertEqual(self.store.get_order("O9")["status"], "needs_clarification")
        correct(self.store, CATALOG, "O9", 0, sku="CAB-2")
        self.restart()
        order = self.store.get_order("O9")
        want = EXPECTED["R9"]["after_reviewer_correction"]
        self.assertEqual((order["status"], order["review_state"]), ("ready_for_review", "corrected"))
        self.assertEqual(order["result"]["total_cents"], want["total_cents"])
        self.assertEqual(order["result"]["findings"], [])
        change = [h for h in self.store.get_history("O9") if h["action"] == "correction"][0]["detail"]
        self.assertEqual(change["before"]["sku"], None)
        self.assertEqual(change["after"], {"sku": "CAB-2", "quantity": 15, "status": "ready_for_review", "total_cents": 40500})


class Robustness(PipelineCase):
    def test_bad_input_does_not_stop_the_batch(self):
        outcomes = self.run_batch()
        self.assertEqual(outcomes["R12"], "failed_input")
        self.assertEqual(outcomes["R1"], "ready_for_review")
        self.assertEqual(summary(self.store)["counts"], {"ready_for_review": 3, "needs_clarification": 6, "failed": 1, "duplicate": 2})

    def test_unreadable_file_is_reported(self):
        broken = Path(self.tmp.name) / "broken.json"
        broken.write_text("{not json")
        items = load_requests([broken, ROOT / "data/starter/orders/seed.json"])
        self.assertIn("could not read file", items[0]["error"])
        self.assertEqual(len(items), 5)

    def test_conflicting_duplicate_is_flagged(self):
        self.run_batch()
        self.assertEqual(self.store.get_request("R10")["disposition"], "duplicate_conflict")
        self.assertEqual(self.store.get_order("O5")["result"]["total_cents"], 18000)  # original draft untouched

    def test_simulated_model_failures_are_visible_and_retryable(self):
        outcomes = self.run_batch(simulate={"R1": "unavailable", "R5": "invalid"})
        self.assertEqual((outcomes["R1"], outcomes["R5"], outcomes["R6"]), ("failed", "failed", "ready_for_review"))
        failed = self.store.get_order("O1")
        self.assertTrue(failed["failure"].startswith("model_unavailable"))
        self.assertEqual(failed["model_run"]["mode"], "simulated-failure")
        self.assertTrue(self.store.get_order("O5")["failure"].startswith("invalid_model_output"))
        self.assertEqual(self.store.get_order("O1")["result"]["lines"], [])  # no invented values
        retried = self.run_batch()
        self.assertEqual(retried["R1"], "ready_for_review")
        self.assertEqual(self.store.get_order("O1")["result"]["total_cents"], 4000)

    def test_missing_replay_response_fails_visibly(self):
        outcomes = {o["id"]: o["outcome"] for o in process_batch(self.store, CATALOG, load_requests(), "replay", Path(self.tmp.name) / "none")}
        self.assertEqual(outcomes["R1"], "failed")
        self.assertIn("no saved model response", self.store.get_order("O1")["failure"])

    def test_review_rules(self):
        self.run_batch()
        with self.assertRaises(ReviewError):
            approve(self.store, "O9")  # unresolved drafts cannot be approved
        bad = correct(self.store, CATALOG, "O9", 0, sku="NOPE-9")
        self.assertEqual(bad["status"], "needs_clarification")
        zero = correct(self.store, CATALOG, "O1", 0, quantity=0)
        self.assertEqual(zero["status"], "needs_clarification")
        fixed = correct(self.store, CATALOG, "O1", 0, quantity=10)
        self.assertEqual(fixed["result"]["total_cents"], 18000)
        self.assertEqual(approve(self.store, "O1")["review_state"], "approved")
        self.assertEqual(summary(self.store)["review"]["approved_by_reviewer"], 1)
        self.assertEqual(len([h for h in self.store.get_history("O1") if h["action"] == "correction"]), 2)

    def test_queue_labels_provenance(self):
        self.run_batch()
        row = next(r for r in queue(self.store) if r["request_id"] == "R1")
        self.assertEqual(row["provenance"], "replayed:simulated-handwritten")

    def test_stale_fixture_is_rejected(self):
        with self.assertRaises(llm.ModelUnavailable):
            llm.load_fixture(SIMULATED, "R1", "different text")


if __name__ == "__main__":
    unittest.main()
