"""SQLite-backed status and settings shared by every Tandem process."""

from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import sqlite3
import time
from uuid import uuid4

from .i18n import LANGUAGES
from .network import DEFAULTS, mirror_endpoints, validate_endpoint
from .transfer import safe_path


def data_home():
    if os.environ.get("TDM_HOME"):
        return Path(os.environ["TDM_HOME"]).expanduser()
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Tandem"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "tandem"


class Store:
    def __init__(self, home=None):
        self.home = Path(home or data_home()).resolve()
        self.home.mkdir(parents=True, exist_ok=True)
        self.path = self.home / "tandem.sqlite3"
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY, source TEXT NOT NULL, repo TEXT NOT NULL,
                    path TEXT NOT NULL, url TEXT NOT NULL, destination TEXT NOT NULL,
                    destination_key TEXT NOT NULL UNIQUE, size INTEGER, sha256 TEXT NOT NULL,
                    received INTEGER NOT NULL DEFAULT 0, total INTEGER, state TEXT NOT NULL,
                    error TEXT NOT NULL DEFAULT '', updated TEXT DEFAULT CURRENT_TIMESTAMP,
                    batch TEXT NOT NULL, manifest INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS task_rates (
                    id INTEGER PRIMARY KEY, speed REAL NOT NULL, sampled REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS tasks_by_state ON tasks(state, id);
                CREATE TABLE IF NOT EXISTS dependencies (
                    parent INTEGER NOT NULL, child INTEGER NOT NULL, PRIMARY KEY (parent, child)
                );
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            yield db
        finally:
            db.close()

    def settings(self):
        with self.connect() as db:
            return self._settings(db)

    @staticmethod
    def _settings(db):
        saved = {row["key"]: json.loads(row["value"]) for row in db.execute("SELECT * FROM settings")}
        settings = DEFAULTS | saved
        if "proxy_enabled" not in saved:
            settings["proxy_enabled"] = bool(settings["proxy"])
        return settings

    def configure(self, values):
        values = dict(values)
        for key, value in values.items():
            if key not in DEFAULTS:
                raise ValueError(f"Unknown setting: {key}")
            if key == "workers":
                value = int(value)
                if not 1 <= value <= 16:
                    raise ValueError("Workers must be in the range 1–16.")
                values[key] = value
            elif key == "region" and value not in {"auto", "cn", "global"}:
                raise ValueError("Region must be auto, cn or global.")
            elif key == "language" and (not isinstance(value, str) or value not in LANGUAGES):
                raise ValueError("Choose a supported interface language.")
            elif key == "proxy_enabled":
                if isinstance(value, str) and value.lower() in {"true", "false"}:
                    values[key] = value.lower() == "true"
                elif not isinstance(value, bool):
                    raise ValueError("Proxy enabled must be true or false.")
            elif key.endswith("_mirror"):
                values[key] = ", ".join(mirror_endpoints(value))
            elif key == "proxy":
                validate_endpoint(value, proxy=True)
            elif key == "destination" and not str(value).strip():
                raise ValueError("Choose a download folder.")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if "proxy" in values and "proxy_enabled" not in values:
                values["proxy_enabled"] = bool(values["proxy"])
            merged = self._settings(db) | values
            if merged["proxy_enabled"] and not merged["proxy"]:
                raise ValueError("Enter a proxy address before enabling the proxy.")
            db.executemany("INSERT OR REPLACE INTO settings VALUES (?, ?)",
                           [(key, json.dumps(value)) for key, value in values.items()])
            db.commit()

    def enqueue(self, source, repo, root, assets):
        paths = [(asset, safe_path(root, asset.path)) for asset in assets]
        ids = []
        batch = uuid4().hex
        manifests = []
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for asset, destination in paths:
                manifest = source == "ollama" and asset.path.startswith("manifests/")
                key = str(destination).casefold()
                existing = db.execute("SELECT * FROM tasks WHERE destination_key=?", (key,)).fetchone()
                if existing:
                    same_url = existing["url"] == asset.url
                    same_bytes = bool(asset.sha256) and existing["sha256"].lower() == asset.sha256.lower()
                    if str(destination) != existing["destination"] or not (same_url or same_bytes):
                        raise ValueError(f"Another resource already uses {destination}. Choose a different output folder.")
                    ids.append(existing["id"])
                    if manifest:
                        manifests.append(existing["id"])
                    if existing["state"] in {"paused", "failed"} or (
                            existing["state"] == "done" and not destination.is_file()):
                        db.execute("""UPDATE tasks SET state='queued', error='', updated=CURRENT_TIMESTAMP
                                      WHERE id=?""", (existing["id"],))
                    continue
                inserted = db.execute("""
                    INSERT INTO tasks (source,repo,path,url,destination,destination_key,size,sha256,
                                       total,state,batch,manifest)
                    VALUES (?,?,?,?,?,?,?,?,?,'queued',?,?)
                """, (source, repo, asset.path, asset.url, str(destination), key, asset.size, asset.sha256,
                      asset.size, batch, manifest))
                ids.append(inserted.lastrowid)
                if manifest:
                    manifests.append(inserted.lastrowid)
            db.executemany("INSERT OR IGNORE INTO dependencies VALUES (?,?)",
                           [(manifest, task) for manifest in manifests for task in ids if task not in manifests])
            db.commit()
        return ids

    def claim(self):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""UPDATE tasks SET state='failed', error='An Ollama blob download failed.',
                          updated=CURRENT_TIMESTAMP WHERE state='queued' AND manifest=1 AND EXISTS (
                          SELECT 1 FROM dependencies JOIN tasks AS blob ON blob.id=dependencies.child
                          WHERE dependencies.parent=tasks.id AND blob.state='failed')""")
            row = db.execute("""SELECT * FROM tasks WHERE state='queued' AND (manifest=0 OR NOT EXISTS (
                    SELECT 1 FROM dependencies JOIN tasks AS blob ON blob.id=dependencies.child
                    WHERE dependencies.parent=tasks.id AND blob.state!='done'
                )) ORDER BY id LIMIT 1""").fetchone()
            if row:
                db.execute("DELETE FROM task_rates WHERE id=?", (row["id"],))
                db.execute("UPDATE tasks SET state='running', updated=CURRENT_TIMESTAMP WHERE id=?", (row["id"],))
            db.commit()
            return row

    def recover(self):
        with self.connect() as db:
            db.execute("""UPDATE tasks SET state=CASE state WHEN 'pausing' THEN 'paused' ELSE 'queued' END
                          WHERE state IN ('running','pausing')""")

    def tasks(self, history=None, ids=None):
        clauses, params = [], []
        if history is not None:
            clauses.append(("state IN" if history else "state NOT IN") + " ('done','failed')")
        if ids is not None:
            if not ids:
                return []
            clauses.append(f"tasks.id IN ({','.join('?' for _ in ids)})")
            params.extend(ids)
        sql = """SELECT tasks.*, task_rates.speed AS speed, task_rates.sampled AS sampled
                 FROM tasks LEFT JOIN task_rates USING (id)"""
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        with self.connect() as db:
            tasks = [dict(row) for row in db.execute(sql + " ORDER BY tasks.id DESC", params)]
        now = time.time()
        for row in tasks:
            sampled = row.pop("sampled")
            fresh = sampled is not None and 0 <= now - sampled < 5
            if row["state"] != "running" or not fresh:
                row["speed"] = None
            row["eta"] = (math.ceil(max(row["total"] - row["received"], 0) / row["speed"])
                          if row["speed"] and row["total"] is not None else None)
        return tasks

    def state(self, task_id):
        with self.connect() as db:
            row = db.execute("SELECT state FROM tasks WHERE id=?", (task_id,)).fetchone()
            return row["state"] if row else None

    def progress(self, task_id, received, total, speed=0):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            changed = db.execute("""UPDATE tasks SET received=?, total=?, updated=CURRENT_TIMESTAMP
                          WHERE id=? AND state='running'""", (received, total, task_id)).rowcount
            if changed:
                db.execute("INSERT OR REPLACE INTO task_rates VALUES (?, ?, ?)", (task_id, speed, time.time()))
            db.commit()

    def finish(self, task_id, state, error=""):
        with self.connect() as db:
            db.execute("""UPDATE tasks SET state=CASE state WHEN 'pausing' THEN 'paused' ELSE ? END,
                          error=?, updated=CURRENT_TIMESTAMP WHERE id=? AND state IN ('running','pausing')""",
                       (state, error, task_id))

    def pause(self, task_id):
        with self.connect() as db:
            changed = db.execute("""UPDATE tasks SET state=CASE state WHEN 'running' THEN 'pausing' ELSE 'paused' END,
                                    updated=CURRENT_TIMESTAMP WHERE id=? AND state IN ('queued','running')""",
                                 (task_id,)).rowcount
        if not changed and self.state(task_id) not in {"paused", "pausing"}:
            raise ValueError(f"Task {task_id} cannot be paused.")

    def resume(self, task_id):
        with self.connect() as db:
            changed = db.execute("""UPDATE tasks SET state='queued', error='', updated=CURRENT_TIMESTAMP
                                    WHERE id=? AND state IN ('paused','failed')""", (task_id,)).rowcount
        if not changed and self.state(task_id) not in {"queued", "running"}:
            raise ValueError(f"Task {task_id} must finish pausing before it can resume.")
