"""The HTTP integration, exercised against a local stub server.

The stub imitates the response SHAPE of the Anthropic and OpenAI APIs so the
request building, parsing, timeout and record/replay code is tested without
a key. It is a test double, not evidence of real model behaviour.
"""
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from intake import llm
from intake.catalog import load_catalog
from intake.pipeline import process_request
from intake.store import Store

ROOT = Path(__file__).resolve().parent.parent
CATALOG = load_catalog(ROOT / "data/starter/orders/seed.json")
EXTRACTION = {"lines": [{"source_quote": "2 individual CAB-1 cables", "requested_text": "CAB-1 cables", "sku": "CAB-1",
                         "quantity": 2, "quantity_text": "2", "quantity_unit": "individual_items"}]}
ITEM = {"id": "R1", "order_ref": "O1", "text": "Please send 2 individual CAB-1 cables.", "source": "test", "error": None,
        "raw": {"id": "R1", "order_ref": "O1", "text": "Please send 2 individual CAB-1 cables."}}


class Stub(BaseHTTPRequestHandler):
    seen = []
    fail_with = None

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Stub.seen.append({"path": self.path, "headers": dict(self.headers), "body": body})
        if Stub.fail_with:
            self.send_response(Stub.fail_with)
            self.end_headers()
            self.wfile.write(b'{"error": "stub failure"}')
            return
        first_turn = len(body["messages"]) <= 2
        if self.path == "/v1/messages":
            block = ({"type": "tool_use", "id": "t1", "name": "search_catalog", "input": {"query": "CAB-1 cables"}} if first_turn
                     else {"type": "tool_use", "id": "t2", "name": "submit_extraction", "input": EXTRACTION})
            reply = {"id": "msg_stub", "content": [block], "stop_reason": "tool_use"}
        else:
            name, args = ("search_catalog", {"query": "CAB-1 cables"}) if first_turn else ("submit_extraction", EXTRACTION)
            reply = {"choices": [{"message": {"content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}}]}
        data = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class LiveIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Stub)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        Stub.seen, Stub.fail_with = [], None

    def env(self, provider):
        return {"MODEL_PROVIDER": provider, "MODEL_ID": "stub-model", "MODEL_API_KEY": "test-key-not-real", "MODEL_BASE_URL": self.url, "MODEL_TIMEOUT_S": "5"}

    def test_anthropic_shape_tool_loop(self):
        got = llm.run_extraction(ITEM["text"], CATALOG, llm.LiveProvider(self.env("anthropic")))
        self.assertEqual(got["extraction"]["lines"][0]["sku"], "CAB-1")
        self.assertEqual(got["lookups"][0]["status"], "unique")
        second = Stub.seen[1]["body"]
        self.assertEqual(second["messages"][2]["content"][0]["type"], "tool_result")  # lookup result went back to the model
        self.assertEqual(second["tool_choice"], {"type": "any"})
        self.assertEqual(Stub.seen[0]["headers"]["X-Api-Key"], "test-key-not-real")

    def test_openai_shape_tool_loop(self):
        got = llm.run_extraction(ITEM["text"], CATALOG, llm.LiveProvider(self.env("openai")))
        self.assertEqual(got["extraction"]["lines"][0]["quantity"], 2)
        self.assertEqual(Stub.seen[1]["body"]["messages"][-1]["role"], "tool")

    def test_openrouter_uses_the_openai_format(self):
        provider = llm.LiveProvider(self.env("openrouter"))
        got = llm.run_extraction(ITEM["text"], CATALOG, provider)
        self.assertEqual(got["extraction"]["lines"][0]["sku"], "CAB-1")
        self.assertEqual(Stub.seen[0]["path"], "/v1/chat/completions")
        self.assertIn("max_tokens", Stub.seen[0]["body"])
        self.assertEqual(provider.describe()["provider"], "openrouter")
        self.assertEqual(Stub.seen[0]["body"]["tool_choice"], "auto")
        self.assertEqual(llm.LiveProvider({"MODEL_PROVIDER": "openrouter", "MODEL_ID": "m", "MODEL_API_KEY": "k"}).base_url, "https://openrouter.ai/api")

    def test_http_error_becomes_model_unavailable(self):
        Stub.fail_with = 500
        with self.assertRaises(llm.ModelUnavailable):
            llm.run_extraction(ITEM["text"], CATALOG, llm.LiveProvider(self.env("anthropic")))

    def test_missing_key_is_reported(self):
        with self.assertRaises(llm.ModelUnavailable):
            llm.LiveProvider({"MODEL_PROVIDER": "anthropic"})

    def test_live_run_is_recorded_then_replayed_without_a_key(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            fixtures = Path(tmp) / "replay"
            old = dict(os.environ)
            os.environ.update(self.env("anthropic"))
            try:
                live_store = Store(Path(tmp) / "live.sqlite")
                self.assertEqual(process_request(live_store, CATALOG, ITEM, "live", fixtures), "ready_for_review")
            finally:
                os.environ.clear()
                os.environ.update(old)
            saved = json.loads((fixtures / "R1.json").read_text())
            self.assertEqual(saved["provenance"], "live-recorded")
            self.assertNotIn("test-key-not-real", json.dumps(saved))  # the key is never written to a fixture
            calls_before = len(Stub.seen)
            replay_store = Store(Path(tmp) / "replay.sqlite")
            self.assertEqual(process_request(replay_store, CATALOG, ITEM, "replay", fixtures), "ready_for_review")
            self.assertEqual(len(Stub.seen), calls_before)  # replay made no HTTP call
            self.assertEqual(replay_store.get_order("O1")["result"], live_store.get_order("O1")["result"])
            self.assertEqual(replay_store.get_order("O1")["model_run"]["provenance"], "replayed:live-recorded")
            live_store.close(); replay_store.close()

    def test_model_never_submitting_is_invalid_output(self):
        class Chatty:
            def describe(self): return {}
            def complete(self, transcript): return {"text": "", "tool_calls": [{"id": "x", "name": "search_catalog", "input": {"query": "hub"}}]}
        with self.assertRaises(llm.InvalidModelOutput):
            llm.run_extraction("hubs", CATALOG, Chatty())

    def test_one_reminder_when_the_model_answers_in_text(self):
        class TextFirst:
            replies = [{"text": "Sure, 2 cables.", "tool_calls": []},
                       {"text": "", "tool_calls": [{"id": "s", "name": "submit_extraction", "input": EXTRACTION}]}]
            seen = []
            def describe(self): return {}
            def complete(self, transcript):
                TextFirst.seen.append([t["role"] for t in transcript])
                return TextFirst.replies.pop(0)
        got = llm.run_extraction(ITEM["text"], CATALOG, TextFirst())
        self.assertEqual(got["extraction"]["lines"][0]["sku"], "CAB-1")
        self.assertEqual(TextFirst.seen[1], ["user", "assistant", "user"])

    def test_text_twice_is_invalid_output(self):
        class Stubborn:
            def describe(self): return {}
            def complete(self, transcript): return {"text": "no", "tool_calls": []}
        with self.assertRaises(llm.InvalidModelOutput):
            llm.run_extraction(ITEM["text"], CATALOG, Stubborn())

    def test_bad_lookup_arguments_are_returned_to_the_model_not_executed(self):
        class Sloppy:
            turn = 0
            def describe(self): return {}
            def complete(self, transcript):
                Sloppy.turn += 1
                if Sloppy.turn == 1:
                    return {"text": "", "tool_calls": [{"id": "a", "name": "search_catalog", "input": {"query": ""}}]}
                return {"text": "", "tool_calls": [{"id": "b", "name": "submit_extraction", "input": {"lines": []}}]}
        got = llm.run_extraction("hello", CATALOG, Sloppy())
        self.assertIn("error", got["lookups"][0])


if __name__ == "__main__":
    unittest.main()
