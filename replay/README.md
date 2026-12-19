# Saved model responses

`python -m intake process --live` writes one JSON file per request here. Each file holds
the real responses of one model run: the model configuration, a hash of the prompt and of
the request text, and every response in the tool loop.

`python -m intake process` (replay, the default) reads these files and makes no model call.

Each file has a `provenance` field. Files here say `live-recorded`. The hand-written test
doubles under `tests/simulated_responses/` say `simulated-handwritten` and are used only by
the unit tests. API keys are never written to these files.
