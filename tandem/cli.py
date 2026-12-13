"""Command line interface for Tandem."""

import argparse
from dataclasses import asdict
import json
import re
import sys
import time

from . import __version__
from .service import catalog_for, enqueue, resolve_input, size_text
from .sources import SOURCES, glob_pattern
from .store import Store
from .worker import start_worker, work


def parser():
    root = argparse.ArgumentParser(prog="tdm", description="Tandem model and dataset downloads")
    root.add_argument("--version", action="version", version=f"Tandem {__version__}")
    sub = root.add_subparsers(dest="command", required=True)

    def choices(command):
        command.add_argument("--source", choices=list(SOURCES), default="")
        command.add_argument("--kind", choices=("model", "dataset"), default="")

    search = sub.add_parser("search", help="Search model and dataset catalogs")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=12)
    search.add_argument("--json", action="store_true")
    choices(search)

    for name, help_text in (("files", "List repository files"), ("download", "Queue repository files")):
        command = sub.add_parser(name, help=help_text)
        command.add_argument("reference", help="Repository ID, Ollama tag or supported URL")
        command.add_argument("--revision", default="")
        filters = command.add_mutually_exclusive_group()
        filters.add_argument("--glob", default="", metavar="WILDCARD", help="Filter paths using *, ? and **")
        filters.add_argument("--filter", default="", metavar="REGEX")
        command.add_argument("--json", action="store_true")
        choices(command)
        if name == "download":
            command.add_argument("--output", "-o", default="", metavar="DIR")
            command.add_argument("--flat", action="store_true", help="Use DIR directly without a repository subfolder")
            command.add_argument("--wait", action="store_true", help="Wait for the queued files")

    for name, help_text in (("status", "Show current tasks"), ("history", "Show completed and failed tasks")):
        command = sub.add_parser(name, help=help_text)
        command.add_argument("--json", action="store_true")
        if name == "status":
            command.add_argument("--follow", action="store_true")

    for name in ("pause", "resume"):
        command = sub.add_parser(name, help=f"{name.title()} one or more task IDs")
        command.add_argument("ids", nargs="+", type=int)

    settings = sub.add_parser("settings", help="Show or change local settings")
    settings.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    sub.add_parser("tui", help="Open the interactive terminal interface")
    return root


def print_json(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def show_tasks(rows, json_output=False):
    if json_output:
        print_json([{key: value for key, value in row.items() if key not in
                     {"url", "sha256", "destination_key", "batch", "manifest"}} for row in rows])
        return
    if not rows:
        print("No tasks.")
    for row in rows:
        total = size_text(row["total"])
        received = size_text(row["received"])
        error = f" · {row['error']}" if row["error"] else ""
        print(f"{row['id']:>5}  {row['state']:<8}  {received} / {total}  "
              f"{row['repo']} / {row['path']}{error}")


def wait_for_tasks(store, ids=None, json_output=False):
    previous = None
    while True:
        rows = store.tasks(history=False if ids is None else None, ids=ids)
        snapshot = [(row["id"], row["state"], row["received"], row["total"], row["error"]) for row in rows]
        if snapshot != previous and not json_output:
            show_tasks(rows)
        previous = snapshot
        if not any(row["state"] in {"queued", "running", "pausing"} for row in rows):
            if json_output:
                show_tasks(rows, True)
            return int(any(row["state"] != "done" for row in rows)) if ids is not None else 0
        time.sleep(.5)


def run(args):
    if args.command == "tui":
        from .tui import main as tui_main
        tui_main()
        return 0
    store = Store()
    if args.command == "search":
        if not 1 <= args.limit <= 100:
            raise ValueError("--limit must be in the range 1–100.")
        results, errors = catalog_for(store).search(args.query, args.source, args.kind, args.limit)
        if args.json:
            print_json({"results": [asdict(row) for row in results], "errors": errors})
        else:
            for row in results:
                print(f"{row.source:<8} {row.kind:<8} {row.name:<36} {row.title}")
                print(f"         {row.url}")
            if not results:
                print("No results.")
            for source, error in errors.items():
                print(f"{SOURCES[source]} · {error}", file=sys.stderr)
        return int(bool(errors) and not results)
    if args.command in {"files", "download"}:
        ref, assets = resolve_input(catalog_for(store), args.reference, args.source, args.kind,
                                    args.revision, args.filter or glob_pattern(args.glob))
        if args.command == "files":
            if args.json:
                print_json([asdict(asset) for asset in assets])
            else:
                for asset in assets:
                    print(f"{size_text(asset.size):>11}  {asset.path}")
        else:
            ids = enqueue(store, ref, assets, args.output, args.flat)
            if args.wait:
                return wait_for_tasks(store, ids, args.json)
            if args.json:
                print_json({"tasks": ids, "source": ref.source, "reference": ref.name})
            else:
                print(f"Queued {len(ids)} file(s) from {SOURCES[ref.source]}. Task IDs: {', '.join(map(str, ids))}")
    elif args.command == "settings":
        if args.set:
            values = dict(item.split("=", 1) for item in args.set)
            store.configure(values)
        print_json(store.settings())
    elif args.command in {"pause", "resume"}:
        action = getattr(store, args.command)
        for task_id in args.ids:
            action(task_id)
        if args.command == "resume":
            start_worker(store)
    elif args.command == "status" and args.follow:
        start_worker(store)
        return wait_for_tasks(store, json_output=args.json)
    elif args.command in {"status", "history"}:
        show_tasks(store.tasks(history=args.command == "history"), args.json)
    return 0


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if not args and sys.stdin.isatty() and sys.stdout.isatty():
        args = ["tui"]
    if args[:1] == ["_desktop_api"]:
        from .desktop_api import stdio_main
        return stdio_main()
    if args[:1] == ["_worker"]:
        work(Store(), float(args[1]))
        return 0
    try:
        return run(parser().parse_args(args))
    except (OSError, ValueError, KeyError, re.error) as error:
        print(f"Tandem · {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
