# AI workflow used during this exercise

## Tools and models

**Development time**
- Claude in the Claude app, used as a coding agent with file and shell tools in a cloud
  workspace. Model `claude-fable-5-2` for most of the build; `claude-opus-5-5` for the
  OpenRouter fixes and the final review. Default settings; no setting was changed.
- Python 3.12 on macOS.
- Antigravity IDE, used as the editor to review, run and commit the code. Its built-in AI
  agent was not used. No other plugins or extensions.
- OpenRouter, to call the model during the live run.

**Inside the application**
- One programmatic model integration in `intake/llm.py`, standard library HTTP only.
  Supports the Anthropic Messages API and OpenAI-style chat completions, including OpenRouter.
- Recorded run: OpenRouter, `anthropic/claude-sonnet-5.5`, December 19, 2026. Each
  `replay/*.json` file also records this under `model_config`.
- Parameters: temperature not set for the recorded run because the model does not support it
  (`MODEL_TEMPERATURE=`; default 0 elsewhere); tool choice `auto` through OpenRouter, where
  forced tool use returned HTTP 400 (`MODEL_TOOL_CHOICE`; `required` elsewhere); one reminder
  turn if the model answers in plain text; max output tokens 1,024; timeout 60 s
  (`MODEL_TIMEOUT_S`); at most 6 turns per request.

## Configuration files

| What | Path | Status |
|---|---|---|
| Application system prompt | `prompts/system.md` | used |
| Tool definitions given to the model | `intake/llm.py` (`TOOLS`) | used |
| Development brief given to the coding agent | `ai-workflow/prompts/development-brief.md` | used |
| Assignment brief | `client-ai-project-research.html` (from Provectus, not committed) | used as input |
| Starter data skill | `ai-workflow/starter-skill-snapshot/generate-assignment-data/SKILL.md` | used as written instructions; not installed |
| Environment variable names | `.env.example`, `ai-workflow/.env.example` | used |
| Custom skills, agent instructions, sub-agents | none | not-used |
| Hooks and hook scripts | none | not-used |
| MCP or tool settings for this exercise | none | not-used |
| Permissions | the app's defaults | default |
| Model routing, context compaction, verifier agent | none | not-used (see below) |

This repo was committed once at submission; earlier states are described in the workflow example below. No user-level configuration affected the exercise, so
nothing was copied or redacted. No secrets are stored; `.env` is git-ignored.

## One workflow example

Instruction (from the development brief): "Deterministic domain validation & math in code
(never trust LLM arithmetic or silent guessing on ambiguity/missing fields)."

What the agent produced first: `validation.py` accepted a quantity when the model's quoted
quantity text appeared anywhere in the quoted line.

How it was checked: a probe fed the validator a plausible model mistake on request R6,
"12 of the 2 m USB-C cables", once with quantity 2 (the cable length) and once with quantity
1 (a substring of "12"). Both were accepted and priced at 6,000 and 3,000 cents; the correct
total is 32,400.

Correction: `quantity_candidates()` in `intake/validation.py`. The code now reads the
quantity from the quote itself, with SKUs and lengths removed, requires exactly one whole
number, and requires the model to agree. Regression test:
`tests/test_rules.py::Validation::test_model_misreading_the_quantity_is_caught`.

## Reproduce or replay

- Requirements: Python 3.10+, nothing to install.
- Replay saved real responses without credentials: `python3 -m intake process`, then
  `python3 scripts/run_checks.py`.
- Record again: copy `.env.example` to `.env`, fill it in, `python3 -m intake reset`,
  `python3 -m intake process --live`.
- No hooks exist, so there is nothing to enable.

## Decisions and limitations

A default setup suited this task: the work is one small application, and the value is in
checking the model, not in orchestrating several. So:

- **Model routing: not used.** Twelve short requests; no measured cost or latency reason.
- **Context compaction: not used.** Each request is a few lines and one tool loop.
- **Sub-agents or a verifier model: not used.** Verification is deterministic code
  (`validation.py`), which is replayable and cannot be talked out of a rule.

**Real failures confirmed the error handling.** The first two live runs failed on configuration: an unsupported provider name, then HTTP 400 because the model rejected forced tool use. In both runs no request crashed the batch, no order was invented, and every request showed the exact error in the queue, while duplicates (R4, R10) and the invalid input (R12) were still handled correctly. I fixed the cause in `intake/llm.py` and re-recorded. Real failures, not only simulated ones, confirmed the error handling.

What I would change with more time: record runs from two models and compare how often each
needs the code to overrule it; let the reviewer add and remove lines.