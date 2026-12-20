# Order Intake & Exception Handling

**Provectus Junior AI Engineer take-home · Alternative A: Order intake** · starter pack `2026-10-02`

![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
![Dependencies](https://img.shields.io/badge/dependencies-none%20(stdlib%20only)-brightgreen)
![Tests](https://img.shields.io/badge/tests-42%20passing-brightgreen)
![Checks](https://img.shields.io/badge/minimum%20demo-5%2F5%20live-brightgreen)
![Replay](https://img.shields.io/badge/replay-no%20API%20key%20needed-blue)

A small local platform for a fictional distributor. It reads customer order requests, asks a
model to extract order lines and look products up in the local catalog, then checks and
prices everything in code. Requests that are unclear go to a clarification queue with a
draft message. A reviewer can correct a draft, and every check is rerun.

> **The model proposes; the code decides.** Products, quantities and prices are re-derived in
> code. If the model and the code disagree, the line stays unresolved and goes to a person.

---

## Contents

- [Results](#results)
- [Quick start](#quick-start)
- [How it works](#how-it-works)
- [Model configuration](#model-configuration)
- [Data and assumptions](#data-and-assumptions)
- [One practical improvement to the intake process](#one-practical-improvement-to-the-intake-process)
- [LLM usage note](#llm-usage-note)
- [Time spent](#time-spent)
- [Known limitations](#known-limitations)

---

## Results

Live run on December 19, 2026 (OpenRouter, `anthropic/claude-sonnet-5.5`), full report in
[`reports/check-results.md`](reports/check-results.md):

| # | Minimum demonstration check | Request | Result |
|---|---|---|---|
| 1 | Normal request becomes the expected draft (2 × CAB-1 = $40.00) | R1 | ✅ PASS |
| 2 | Unknown product stays unresolved, with a clarification draft | R2 | ✅ PASS |
| 3 | Ambiguous quantity ("two boxes") is flagged, not guessed | R3 | ✅ PASS |
| 4 | Duplicate creates no second order; reprocessing changes nothing | R4 | ✅ PASS |
| 5 | Reviewer correction is saved, rechecked and survives a restart ($405.00) | R9 | ✅ PASS |

All 12 requests match the hand-written answer key. Queue at the end of the run:
**4** ready for review · **5** need clarification · **1** failed (deliberately invalid input) ·
**2** duplicates · **9** draft orders (duplicates not counted).

Video walkthrough (about 4 minutes): [Loom](https://www.loom.com/share/a00e062a64624beb88910a4bbef1cace) · Written walkthrough: [`SUBMISSION_WALKTHROUGH.md`](SUBMISSION_WALKTHROUGH.md)

The first two live attempts failed on configuration, not on the logic. The code did not
recognize `openrouter` as a provider, and then the model rejected forced tool use (HTTP 400).
Both were fixed in `intake/llm.py`, and the run was recorded after the fixes. In both failed
runs no request crashed the batch and no order was invented: every request showed the exact
error, while duplicates and the invalid input were still handled correctly. Replay without a
key gives the same results.

---

## Quick start

Python 3.10 or newer. No packages to install; it uses the standard library only.

```bash
python3 -m intake process            # replay saved real model responses (no API key)
python3 -m intake serve              # review queue at http://127.0.0.1:8000
python3 -m unittest discover -s tests -t .
python3 scripts/verify_expected.py   # re-derive the answer key's totals
python3 scripts/run_checks.py        # five minimum-demonstration checks -> reports/check-results.md
```

Other commands: `python3 -m intake summary` (counts and reasons as JSON),
`python3 -m intake reset` (delete the local database, `var/intake.sqlite`).

### Live model calls

Copy `.env.example` to `.env`, set `MODEL_PROVIDER` (`anthropic`, `openai` or `openrouter`),
`MODEL_ID` and `MODEL_API_KEY`, then:

```bash
python3 -m intake reset
python3 -m intake process --live     # calls the model and saves each response under replay/
```

### Replay without an API key

`python3 -m intake process` reads `replay/<request id>.json` and makes no network call. The
lookups, validation, pricing and storage all run again on the saved responses. Each saved
file records the model configuration and a hash of the prompt and request text; a file
recorded for different request text is refused. API keys are never written to these files.

### Telling live, replayed and simulated apart

| Label shown in the queue and the report | Meaning |
|---|---|
| `live` / `live-call` | a new model call in this run |
| `replay` / `replayed:live-recorded` | a saved real response from `replay/` |
| `replayed:simulated-handwritten` | a hand-written test double from `tests/simulated_responses/` (unit tests only) |
| `simulated-failure` | a deliberate failure: `python3 -m intake process --simulate-failure R7=unavailable` or `R7=invalid` |

---

## How it works

```mermaid
flowchart LR
    A[data/*.json] --> B[load_requests<br/>pipeline.py]
    B --> C{duplicate or<br/>bad input?}
    C -- yes --> Q[(SQLite<br/>store.py)]
    C -- no --> D[model tool loop<br/>llm.py]
    D <--> L[search_catalog<br/>catalog.py]
    D --> E[validate + price<br/>validation.py · pricing.py]
    E --> Q
    Q --> R[review queue<br/>server.py]
    R -- correction --> E
```

| File | Job |
|---|---|
| `intake/pipeline.py` | load requests, isolate bad input, duplicates and idempotency, corrections, summary |
| `intake/llm.py` | one bounded tool loop (max 6 turns); live, replay and simulated-failure modes; fixtures |
| `intake/catalog.py` | the only tool the model can call: a deterministic catalog lookup |
| `intake/schema.py` | strict checks on the model's output and on its lookup arguments |
| `intake/validation.py` | domain checks, clarification draft, status; rerun after every correction |
| `intake/pricing.py` | integer-cent pricing and the 10% bulk discount, half-up |
| `intake/store.py` | SQLite: original requests, one order per order reference, history |
| `intake/server.py`, `intake/static/index.html` | local review queue |
| `prompts/system.md` | the model's instructions |

### What the model does and what the code does

The model reads the request, splits it into lines, calls `search_catalog` for each product
wording, and submits a structured extraction. It never prices anything.

The code does not trust that extraction:

- **Product.** The code runs the lookup again on the customer's wording. A SKU is accepted
  only if the lookup finds exactly one entry and the model proposed the same one. Otherwise
  the line stays unresolved (`unknown_product`, `ambiguous_product` or `product_mismatch`).
- **Quantity.** The code reads the quantity from the quoted text itself, ignoring digits in
  SKUs and lengths such as "2 m". It must find exactly one whole number and the model must
  agree. Box, pack and similar words always need clarification; pack sizes are never inferred.
- **Grounding.** Each line's quote must appear in the original request.
- **Price.** Unit price from the catalog, discount and total computed in integer cents.
- **Clarification draft.** Built from the checked findings. The model's own wording is stored
  and shown separately, labelled as unchecked.

### Statuses

| Status | Meaning |
|---|---|
| `ready_for_review` | the draft passed every automatic check. It is **not** approved. |
| `needs_clarification` | at least one line is unresolved; a clarification draft is saved. |
| `failed` | unusable input, model unavailable, or invalid model output. Nothing is invented. |
| `duplicate` | same order reference as an existing order. No model call, no new draft. |

Review state is separate: `unreviewed`, `corrected` (a reviewer changed a field) or `approved`
(a reviewer approved a draft that passes every check). The summary reports these separately,
so a structurally valid draft is never counted as a reviewed order.

### Idempotency

There is one order row per order reference. A second request with the same reference is
recorded as a duplicate of the first and never reaches the model. Running the whole batch
again changes nothing (`already_processed`), except that a request whose model call failed
is retried.

---

## Model configuration

One model, one prompt, no routing: with twelve short requests there is no measured reason to
route. No context compaction (each request is a few lines) and no sub-agents.

| Setting | Value |
|---|---|
| Recorded run | OpenRouter, `anthropic/claude-sonnet-5.5`, December 19, 2026 |
| Temperature | not set: this model does not support it (`MODEL_TEMPERATURE=` turns it off; default 0 elsewhere) |
| Tool choice | `auto` through OpenRouter, where forced tool use returned HTTP 400; `required` by default elsewhere (`MODEL_TOOL_CHOICE`) |
| Reminder turn | if the model answers in plain text, one reminder to use the tools; a second text-only answer is recorded as invalid model output. Not needed in the recorded run (every request took 2 model turns) |
| Output limit | 1,024 tokens |
| Timeout / turns | 60 seconds (`MODEL_TIMEOUT_S`) / at most 6 turns per request |

I used OpenRouter so that one API key gives access to models from several providers,
including Claude, at per-token prices. Provider and model ID come from `.env` and are
recorded in every `replay/*.json` under `model_config`.

---

## Data and assumptions

See [`data/GENERATION.md`](data/GENERATION.md) for the supplied files, the eight added
requests, how the answer key was checked, and six ambiguities in the supplied rules.

`reports/check-results.md` is written by `scripts/run_checks.py`. It shows expected and
observed behaviour for the five minimum-demonstration checks and for all twelve requests, and
states which kind of model responses it used.

---

## One practical improvement to the intake process

Most exceptions in this data come from customers naming a product family ("USB-C cables",
"the usual cable": R3, R8, R9) or a container ("two boxes": R3). Neither can be priced from
the catalog. An order form or email template that asks for the SKU and a count of individual
items would remove both. The queue shows this suggestion with the request IDs behind it.

---

## LLM usage note

- **Tools and models used to build this:** Claude in the Claude app, working as a coding
  agent with file and shell tools in a cloud workspace. Model `claude-fable-5-2` for most of
  the build; `claude-opus-5-5` for the OpenRouter fixes and the final review. It wrote the
  code, tests, data additions and documentation. See [`ai-workflow/`](ai-workflow/) for the
  full record.
- **Representative instruction:** `ai-workflow/prompts/development-brief.md`, in particular
  "Deterministic domain validation and math in code (never trust LLM arithmetic or silent
  guessing on ambiguity/missing fields)".
- **One correction.** The first version of `validation.py` accepted a quantity when the
  model's `quantity_text` appeared somewhere in the quoted text. A review probe fed it a
  misread of R6, "12 of the 2 m USB-C cables" with quantity 2 (the cable length), and then
  quantity 1 (a substring of "12"). Both passed as valid drafts priced at 6,000 and 3,000
  cents instead of 32,400. The fix was `quantity_candidates()`: the code now reads the
  quantity from the quote itself, removing SKUs and lengths first, and the model must agree.
  Regression test: `test_model_misreading_the_quantity_is_caught` in `tests/test_rules.py`.
- **What I checked by hand.** After the live run I opened `replay/R6.json` and read the
  model's extraction. For "12 of the 2 m USB-C cables" it gave quantity 12 and product CAB-2,
  which matches the answer key (32,400 cents for that line), so the case the bug was about
  was handled correctly by the real model too.
- **Verification steps:** the answer key was written before the app ran and is re-derived by
  separate arithmetic; adversarial tests feed wrong model output to the validator (an unknown
  product mapped to a hub, a guessed box size, an invented quote); the review page was driven
  in a browser to confirm a correction and a simulated failure display correctly.

---

## Time spent

About 5 hours in total: starter audit and data about 1 hour, building with Claude about 2
hours, live runs and fixing the two configuration errors about 1 hour, checking and
documentation about 1 hour.

---

## Known limitations

- Twelve fictional requests are a demonstration, not evidence of accuracy on other data.
- The description matcher is strict word matching. It will send some reasonable wordings
  ("two metre cable") to clarification rather than risk a wrong match.
- A reviewer can change the product and quantity of an existing line but cannot add or remove
  a line. A request where the model found no lines needs clarification.
- The clarification draft is a fixed template built from findings; it is not sent anywhere.
- Text requests only. No attachments or images.
- The review page is single-user and local, with no authentication.
- If the prompt changes, saved responses still replay (the prompt hash is recorded so the
  mismatch can be seen) but they should be re-recorded with `--live`.
- The recorded run used one model through OpenRouter. The direct Anthropic and OpenAI paths
  are tested only against a local stub that imitates their response shapes.
