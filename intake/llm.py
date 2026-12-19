"""Model integration: one bounded tool loop, with live, replay and simulated-failure modes.

Every model response is saved as a fixture under replay/, so a reviewer can
re-run the whole pipeline without an API key. Each fixture carries a
`provenance` label: "live-recorded" (a real call) or "simulated-handwritten"
(test doubles under tests/). Simulated failures never touch fixtures.
"""
import hashlib
import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from .catalog import lookup
from .schema import InvalidModelOutput, validate_extraction, validate_lookup_args

ROOT = Path(__file__).resolve().parent.parent
SYSTEM_PROMPT = (ROOT / "prompts" / "system.md").read_text()
MAX_TURNS = 6
MAX_OUTPUT_TOKENS = 1024
NUDGE = "Use the tools: call search_catalog for each product, then submit_extraction. Do not answer in plain text."

TOOLS = [
    {
        "name": "search_catalog",
        "description": "Search the local product catalog. Returns status unique, ambiguous or unknown, with candidate entries.",
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "The customer's product wording, without the quantity."}},
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "submit_extraction",
        "description": "Submit the extracted order lines. Call exactly once, after the catalog searches.",
        "input_schema": {
            "type": "object",
            "properties": {
                "lines": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "source_quote": {"type": "string"},
                            "requested_text": {"type": "string"},
                            "sku": {"type": ["string", "null"]},
                            "quantity": {"type": ["integer", "null"]},
                            "quantity_text": {"type": ["string", "null"]},
                            "quantity_unit": {"type": "string", "enum": ["individual_items", "box_or_pack", "unclear"]},
                        },
                        "required": ["source_quote", "requested_text", "sku", "quantity", "quantity_text", "quantity_unit"],
                    },
                },
                "clarification_draft": {"type": ["string", "null"]},
                "notes": {"type": ["string", "null"]},
            },
            "required": ["lines"],
        },
    },
]


class ModelUnavailable(Exception):
    pass


def prompt_sha() -> str:
    return hashlib.sha256((SYSTEM_PROMPT + json.dumps(TOOLS, sort_keys=True)).encode()).hexdigest()[:16]


def text_sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


# ---------------------------------------------------------------- providers

def _post(url: str, headers: dict, body: dict, timeout: float) -> dict:
    request = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"content-type": "application/json", **headers})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        raise ModelUnavailable(f"model API returned HTTP {error.code}: {error.read()[:300].decode(errors='replace')}") from error
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as error:
        raise ModelUnavailable(f"model API call failed: {error}") from error


class LiveProvider:
    """Calls a real model. Supports the Anthropic Messages API and OpenAI-style chat completions."""

    def __init__(self, env=os.environ):
        self.provider = env.get("MODEL_PROVIDER", "anthropic").lower()
        self.gateway = None
        if self.provider == "openrouter":  # OpenRouter speaks the OpenAI chat-completions format
            self.provider, self.gateway = "openai", "openrouter"
        self.model = env.get("MODEL_ID", "")
        self.key = env.get("MODEL_API_KEY", "")
        self.timeout = float(env.get("MODEL_TIMEOUT_S", "60"))
        self.temperature = env.get("MODEL_TEMPERATURE", "0")
        # "required" forces a tool call; some models (e.g. Claude with extended thinking on
        # OpenRouter) reject that, so "auto" is allowed and the loop nudges once instead.
        self.tool_choice = env.get("MODEL_TOOL_CHOICE", "").strip().lower()
        default_url = {"anthropic": "https://api.anthropic.com", "openai": "https://api.openai.com"}.get(self.provider)
        if self.gateway == "openrouter":
            default_url = "https://openrouter.ai/api"
        self.base_url = env.get("MODEL_BASE_URL", default_url or "").rstrip("/")
        if not self.tool_choice:
            self.tool_choice = "auto" if self.gateway == "openrouter" else "required"
        if self.tool_choice not in ("auto", "required"):
            raise ModelUnavailable("MODEL_TOOL_CHOICE must be auto or required")
        if self.provider not in ("anthropic", "openai"):
            raise ModelUnavailable(f"MODEL_PROVIDER must be anthropic, openai or openrouter, not {self.provider!r}")
        if not self.key or not self.model:
            raise ModelUnavailable("MODEL_API_KEY and MODEL_ID must be set for live calls (see .env.example)")

    def describe(self) -> dict:
        return {"provider": self.gateway or self.provider, "model": self.model, "temperature": self.temperature, "tool_choice": self.tool_choice, "max_output_tokens": MAX_OUTPUT_TOKENS}

    def complete(self, transcript: list[dict]) -> dict:
        return self._anthropic(transcript) if self.provider == "anthropic" else self._openai(transcript)

    def _anthropic(self, transcript):
        messages = []
        for turn in transcript:
            if turn["role"] == "user":
                messages.append({"role": "user", "content": turn["text"]})
            elif turn["role"] == "assistant":
                content = [{"type": "text", "text": turn["text"] or "(no text)"}] if turn.get("text") or not turn["tool_calls"] else []
                content += [{"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["input"]} for c in turn["tool_calls"]]
                messages.append({"role": "assistant", "content": content})
            else:
                messages.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": r["id"], "content": r["content"]} for r in turn["results"]]})
        body = {"model": self.model, "max_tokens": MAX_OUTPUT_TOKENS, "system": SYSTEM_PROMPT, "messages": messages,
                "tools": TOOLS, "tool_choice": {"type": "any" if self.tool_choice == "required" else "auto"}}
        if self.temperature != "":
            body["temperature"] = float(self.temperature)
        raw = _post(f"{self.base_url}/v1/messages", {"x-api-key": self.key, "anthropic-version": "2023-06-01"}, body, self.timeout)
        blocks = raw.get("content") or []
        return {
            "text": "".join(b.get("text", "") for b in blocks if b.get("type") == "text"),
            "tool_calls": [{"id": b["id"], "name": b["name"], "input": b["input"]} for b in blocks if b.get("type") == "tool_use"],
            "raw": raw,
        }

    def _openai(self, transcript):
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        for turn in transcript:
            if turn["role"] == "user":
                messages.append({"role": "user", "content": turn["text"]})
            elif turn["role"] == "assistant":
                message = {"role": "assistant", "content": turn.get("text") or None}
                if turn["tool_calls"]:
                    message["tool_calls"] = [{"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": json.dumps(c["input"])}}
                                             for c in turn["tool_calls"]]
                else:
                    message["content"] = turn.get("text") or "(no text)"
                messages.append(message)
            else:
                messages += [{"role": "tool", "tool_call_id": r["id"], "content": r["content"]} for r in turn["results"]]
        tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["input_schema"]}} for t in TOOLS]
        limit_name = "max_tokens" if self.gateway == "openrouter" else "max_completion_tokens"
        body = {"model": self.model, limit_name: MAX_OUTPUT_TOKENS, "messages": messages, "tools": tools, "tool_choice": self.tool_choice}
        if self.temperature != "":
            body["temperature"] = float(self.temperature)
        raw = _post(f"{self.base_url}/v1/chat/completions", {"authorization": f"Bearer {self.key}"}, body, self.timeout)
        try:
            message = raw["choices"][0]["message"]
            calls = []
            for call in message.get("tool_calls") or []:
                try:
                    arguments = json.loads(call["function"]["arguments"])
                except json.JSONDecodeError:
                    arguments = {"_unparseable_arguments": call["function"]["arguments"]}
                calls.append({"id": call["id"], "name": call["function"]["name"], "input": arguments})
        except (KeyError, IndexError, TypeError) as error:
            raise ModelUnavailable(f"unexpected model API response shape: {error}") from error
        return {"text": message.get("content") or "", "tool_calls": calls, "raw": raw}


class ReplayProvider:
    """Replays the saved responses of one earlier run. Needs no API key."""

    def __init__(self, fixture: dict):
        self.fixture = fixture
        self.responses = list(fixture["responses"])

    def describe(self) -> dict:
        return dict(self.fixture.get("model_config", {}), replayed_from=self.fixture.get("recorded_at"))

    def complete(self, transcript):
        if not self.responses:
            raise InvalidModelOutput("replay fixture has no more saved responses")
        return self.responses.pop(0)


class SimulatedFailure:
    """A labelled, deliberate failure used to demonstrate error handling."""

    def __init__(self, kind: str):
        if kind not in ("unavailable", "invalid"):
            raise ValueError("simulated failure kind must be 'unavailable' or 'invalid'")
        self.kind = kind

    def describe(self):
        return {"simulated_failure": self.kind}

    def complete(self, transcript):
        if self.kind == "unavailable":
            raise ModelUnavailable("SIMULATED: model unavailable")
        return {"text": "SIMULATED invalid output", "tool_calls": [
            {"id": "sim-1", "name": "submit_extraction", "input": {"lines": "not-a-list"}}], "raw": {"simulated": True}}


# ---------------------------------------------------------------- the loop

def run_extraction(request_text: str, catalog: list[dict], provider) -> dict:
    """Ask the model for an extraction, serving its catalog lookups locally.

    Returns {"extraction", "lookups", "responses"}. Raises ModelUnavailable or
    InvalidModelOutput; the caller turns those into visible failed statuses.
    The exception carries `.responses` so real responses are still saved.
    """
    transcript = [{"role": "user", "text": f"<customer_request>\n{request_text}\n</customer_request>"}]
    responses, lookups, nudged = [], [], False
    try:
        for _ in range(MAX_TURNS):
            response = provider.complete(transcript)
            responses.append(response)
            calls = response.get("tool_calls") or []
            if not calls:
                if nudged:
                    raise InvalidModelOutput("model replied without calling a tool, even after a reminder")
                nudged = True
                transcript.append({"role": "assistant", "text": response.get("text", ""), "tool_calls": []})
                transcript.append({"role": "user", "text": NUDGE})
                continue
            results = []
            for call in calls:
                if call["name"] == "submit_extraction":
                    return {"extraction": validate_extraction(call["input"]), "lookups": lookups, "responses": responses}
                if call["name"] != "search_catalog":
                    raise InvalidModelOutput(f"model called an unknown tool: {call['name']!r}")
                try:
                    found = lookup(catalog, validate_lookup_args(call["input"]))
                    lookups.append(found)
                    results.append({"id": call["id"], "content": json.dumps(found)})
                except InvalidModelOutput as error:
                    lookups.append({"invalid_arguments": call["input"], "error": str(error)})
                    results.append({"id": call["id"], "content": json.dumps({"error": str(error)})})
            transcript.append({"role": "assistant", "text": response.get("text", ""), "tool_calls": calls})
            transcript.append({"role": "tool", "results": results})
        raise InvalidModelOutput(f"model did not submit an extraction within {MAX_TURNS} turns")
    except (InvalidModelOutput, ModelUnavailable) as error:
        error.responses, error.lookups = responses, lookups
        raise


# ---------------------------------------------------------------- fixtures

def fixture_path(fixtures_dir: Path, request_id: str) -> Path:
    return Path(fixtures_dir) / f"{request_id}.json"


def save_fixture(fixtures_dir: Path, request_id: str, request_text: str, provider, responses: list[dict]) -> Path:
    path = fixture_path(fixtures_dir, request_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "request_id": request_id,
        "provenance": "live-recorded",
        "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model_config": provider.describe(),
        "prompt_sha": prompt_sha(),
        "request_sha": text_sha(request_text),
        "responses": responses,
    }, indent=2))
    return path


def load_fixture(fixtures_dir: Path, request_id: str, request_text: str) -> dict:
    path = fixture_path(fixtures_dir, request_id)
    if not path.exists():
        raise ModelUnavailable(f"no saved model response for {request_id} in {fixtures_dir}; run with --live once to record it")
    fixture = json.loads(path.read_text())
    if fixture.get("request_sha") != text_sha(request_text):
        raise ModelUnavailable(f"saved response for {request_id} was recorded for different request text; re-record with --live")
    return fixture