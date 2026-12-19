"""Command line entry point.  python -m intake <command>

  process   run the batch (default: --replay saved real responses, no API key)
  summary   print queue counts and exception reasons
  serve     open the local review queue at http://127.0.0.1:8000
  reset     delete the local database
"""
import argparse
import json
import os
import sys
from pathlib import Path

from .catalog import load_catalog
from .pipeline import ROOT, load_requests, process_batch, summary
from .store import Store

DEFAULT_DB = ROOT / "var" / "intake.sqlite"
SEED = ROOT / "data/starter/orders/seed.json"


def load_env(path=ROOT / ".env"):
    """Read KEY=value lines from .env into the environment (existing variables win)."""
    if path.exists():
        for raw in path.read_text().splitlines():
            if raw.strip() and not raw.strip().startswith("#") and "=" in raw:
                key, value = raw.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def parse_simulate(pairs):
    simulate = {}
    for pair in pairs or []:
        request_id, _, kind = pair.partition("=")
        if kind not in ("unavailable", "invalid"):
            sys.exit(f"--simulate-failure expects ID=unavailable or ID=invalid, got {pair!r}")
        simulate[request_id] = kind
    return simulate


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m intake", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", default=str(DEFAULT_DB))
    commands = parser.add_subparsers(dest="command", required=True)
    process = commands.add_parser("process")
    mode = process.add_mutually_exclusive_group()
    mode.add_argument("--replay", action="store_true", help="replay saved real model responses (default; no API key needed)")
    mode.add_argument("--live", action="store_true", help="call the model and save each response under replay/")
    process.add_argument("--fixtures", default=str(ROOT / "replay"))
    process.add_argument("--simulate-failure", action="append", metavar="ID=KIND", help="label one request as a simulated failure: unavailable or invalid")
    commands.add_parser("summary")
    serve = commands.add_parser("serve")
    serve.add_argument("--port", type=int, default=8000)
    commands.add_parser("reset")
    args = parser.parse_args(argv)

    if args.command == "reset":
        Path(args.db).unlink(missing_ok=True)
        print(f"removed {args.db}")
        return
    load_env()
    store, catalog = Store(args.db), load_catalog(SEED)
    if args.command == "process":
        chosen = "live" if args.live else "replay"
        print(f"mode: {chosen}" + (" (new model calls)" if args.live else " (saved responses, no model calls)"))
        for outcome in process_batch(store, catalog, load_requests(), chosen, Path(args.fixtures), parse_simulate(args.simulate_failure)):
            print(f"  {outcome['id']:<28} {outcome['outcome']}")
        print(json.dumps(summary(store)["counts"]))
    elif args.command == "summary":
        print(json.dumps(summary(store), indent=2))
    elif args.command == "serve":
        from .server import serve as run_server
        run_server(store, catalog, args.port)


if __name__ == "__main__":
    main()
