You are completing the Provectus Junior AI Engineer take-home assignment end-to-end inside a local Git repository, strictly following the attached assignment brief (`client-ai-project-research.html`), the starter pack (`tasks/<task>/`), and `AboutProvectus.pdf`.

### 0. Non-Negotiable Constraints & Scope Discipline
- Complete **ONE** assignment only (target **Alternative A: Order intake** by default, or **Alternative D: Business investigation** if `tasks/orders/` is missing/incomplete). Do not build cloud deployments, auth, external integrations, or multi-agent swarms.
- Treat the starter pack's `domain.md`, seed files, and `expected-seed-results.json` as source of truth. Never alter frozen expected results to make checks pass.
- Keep secrets/tokens/private URLs out of Git; provide `.env.example` with placeholders and document redactions.
- Do **not** invent unrequested buzzword architecture. Only include:
  - **Model routing**: ONLY if there is a concrete, benchmarked reason (e.g., fast/cheap structured pass vs. escalation on ambiguous cases) and it remains 100% replayable. Otherwise use a single documented model config.
  - **Compaction**: ONLY if multi-turn/query context grows large; preserve IDs, versions, supersession metadata, and error provenance.
  - **Sub-agents**: At most ONE narrow verification/audit pass (e.g., schema/citation/idempotency auditor), never a swarm.
  - Omit `jev`, `rsi`, and `swarm` from the deliverable.

### 1. Phase 1 — Selection & Starter Audit (Budget: ~30–60 min)
1. Inspect `tasks/` and `ai-workflow/` templates in the starter pack.
2. Confirm the chosen assignment (A or D), its `domain.md` rules, rounding/currency/date semantics, duplicate rules, and worked examples.
3. Run baseline checks/inspection and record any ambiguities in the supplied rules (do not invent industry policies).
4. Plan dataset extensions (e.g., ~10 requests for A, keeping seed cases intact, plus a reviewer-correction scenario) and independently compute expected outputs for all 5+ reference cases in a separate expected-results file.

### 2. Phase 2 — Core Implementation & Storage
1. Build a clean, typed local application (Python + SQLite or structured JSON storage + minimal local review UI/CLI).
2. Implement:
   - Input loading with stable IDs and per-item failure isolation (malformed input does not crash the batch).
   - Programmatic LLM integration with strict schema validation and timeout/error handling.
   - Deterministic domain validation & math in code (never trust LLM arithmetic or silent guessing on ambiguity/missing fields).
   - Idempotent reprocessing (duplicates do not create second orders or inflate counts).
   - Reviewer correction workflow that persists edits, reruns relevant checks, preserves audit history, and survives restarts.
3. Add a `--replay` mode that replays saved real model responses **without** requiring an API key, clearly distinguishing live calls, cached/replayed responses, and simulated failures.

### 3. Phase 3 — Verification & Minimum Demonstration
1. Implement automated tests covering all 5 minimum demonstration checks for the chosen assignment.
2. Execute real model calls (if credentials are available in the environment) and save sanitized response/replay fixtures; if no live key is available, clearly label cached/simulated runs and document the exact command to run live calls.
3. Generate a summary check report (expected vs. observed, any unresolved failures, and clear distinction between structurally valid drafts and human-reviewed/approved records).

### 4. Phase 4 — AI Workflow Artifacts & Submission Readiness
1. Populate `ai-workflow/manifest.json` and `ai-workflow/README.md` from the starter pack templates:
   - Document every skill, prompt, tool/model version, hook/script, and any optional routing/compaction/verifier component.
   - Explicitly mark unused components (`not-used`, `default`, or `not-exportable`) with reasons.
2. Write `README.md` covering: setup/run commands, `--replay` usage, architecture, data assumptions, time spent, known limitations, and a concrete **LLM usage note** (one AI output you checked, caught an issue in, and corrected).
3. Draft a concise 3–5 minute walkthrough script / slide outline (`SUBMISSION_WALKTHROUGH.md`).
4. Run a final repo hygiene check (no `.env` secrets, tests passing, replay working offline, `git status` clean).

### Output Format
- Summarize what was built and verified with exact file paths.
- Present the 5-check results table (Expected / Observed / Status).
- List any remaining blockers or manual steps needed before sending to Provectus.