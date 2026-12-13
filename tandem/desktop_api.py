"""Local interface operations and the desktop process's JSON-lines protocol."""

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
import json
import re
import sqlite3
import sys
from threading import Lock
from uuid import uuid4

from .credentials import CredentialVault, TOKEN_VARIABLES
from .i18n import DEFAULT_LANGUAGE, LANGUAGES, messages
from .service import catalog_for, enqueue, resolve_input
from .sources import SOURCES, glob_pattern
from .store import Store
from .worker import start_worker


class DesktopSession:
    def __init__(self, store):
        self.store = store
        self.credentials = CredentialVault(store.home)
        self.previews = OrderedDict()
        self.lock = Lock()

    def call(self, method, args):
        if method == "settings":
            return self.store.settings()
        if method == "localization":
            language = self.store.settings()["language"]
            if language not in LANGUAGES:
                language = DEFAULT_LANGUAGE
            return {"language": language, "languages": LANGUAGES, "messages": messages(language)}
        if method == "configure":
            self.store.configure(args["settings"])
            return self.store.settings()
        if method == "auth_status":
            return {source: self.credentials.status(source) for source in TOKEN_VARIABLES}
        if method in {"auth_set", "auth_remove"}:
            source = args["source"]
            if method == "auth_set":
                self.credentials.set(source, args["token"])
            else:
                self.credentials.remove(source)
            return self.credentials.status(source)
        if method == "history_path":
            task = args["id"]
            if type(task) is not int or task < 1:
                raise ValueError("Choose a download record.")
            rows = self.store.tasks(history=True, ids=[task])
            if not rows:
                raise ValueError("Download history record not found.")
            return rows[0]["destination"]
        if method == "tasks":
            rows = self.store.tasks(history=None if args.get("history") else False)
            result = {"queue": [], "history": []}
            for row in rows:
                group = "history" if row["state"] in {"done", "failed"} else "queue"
                result[group].append(self.public_task(row))
            if args.get("language"):
                result["language"] = self.store.settings()["language"]
            return result
        if method in {"pause", "resume"}:
            task = args["id"]
            if type(task) is not int or task < 1:
                raise ValueError("Choose a download task.")
            getattr(self.store, method)(task)
            if method == "resume":
                start_worker(self.store)
            return None
        if method in {"search", "resolve"}:
            return self.catalog_request(method, args)
        if method == "enqueue":
            return self.queue_selection(args)
        raise ValueError("Unknown interface command.")

    @staticmethod
    def public_task(row):
        return {key: row[key] for key in ("id", "source", "repo", "path", "destination",
                                          "received", "total", "state", "error", "updated", "speed", "eta")}

    def catalog_request(self, method, args):
        source, kind = args.get("source", ""), args.get("kind", "")
        if source not in ("", *SOURCES) or kind not in {"", "model", "dataset"}:
            raise ValueError("Choose a valid source and resource type.")
        catalog = catalog_for(self.store)
        if method == "search":
            text = args["query"].strip()
            if not text:
                raise ValueError("Enter a search query.")
            rows, errors = catalog.search(text, source, kind, 12)
            return {"results": [asdict(row) for row in rows], "errors": errors}
        ref, assets = resolve_input(catalog, args["reference"], source, kind,
                                    args.get("revision", ""), glob_pattern(args.get("pattern", "")))
        token = uuid4().hex
        with self.lock:
            self.previews[token] = (ref, assets)
            if len(self.previews) > 6:
                self.previews.popitem(last=False)
        return {"id": token, "ref": asdict(ref),
                "files": [{"path": asset.path, "size": asset.size} for asset in assets]}

    def queue_selection(self, args):
        with self.lock:
            selection = self.previews.get(args["preview"])
        if selection is None:
            raise ValueError("Refresh the file list and select the files again.")
        ref, assets = selection
        indices = args["indices"]
        if not indices or any(type(index) is not int or not 0 <= index < len(assets) for index in indices):
            raise ValueError("Choose at least one file.")
        chosen = [assets[index] for index in sorted(set(indices))]
        ids = enqueue(self.store, ref, chosen, args.get("destination", ""), bool(args.get("flat", False)))
        return {"ids": ids}


def stdio_main():
    session = DesktopSession(Store())
    if any(row["state"] in {"queued", "running", "pausing"} for row in session.store.tasks(history=False)):
        start_worker(session.store)
    output_lock = Lock()

    def respond(line):
        request_id = None
        try:
            request = json.loads(line)
            request_id = request["id"]
            value = session.call(request["method"], request["params"])
            result = {"id": request_id, "value": value}
        except (OSError, ValueError, KeyError, TypeError, AttributeError, re.error, sqlite3.Error) as error:
            result = {"id": request_id, "error": str(error)}
        with output_lock:
            print(json.dumps(result, ensure_ascii=True), flush=True)

    with ThreadPoolExecutor(max_workers=4) as pool:
        for line in sys.stdin:
            pool.submit(respond, line)
    return 0
