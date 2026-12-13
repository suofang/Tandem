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
from .transfer import partial_paths, safe_path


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

            db.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(tasks)")}
            for name, definition in {
                "created": "REAL", "started": "REAL", "elapsed": "REAL NOT NULL DEFAULT 0",
                "delete_files": "INTEGER NOT NULL DEFAULT 0",
            }.items():
                if name not in columns:
                    db.execute(f"ALTER TABLE tasks ADD COLUMN {name} {definition}")
            db.execute("CREATE TABLE IF NOT EXISTS task_sequence (singleton INTEGER PRIMARY KEY, last_id INTEGER NOT NULL)")
            db.execute("INSERT OR IGNORE INTO task_sequence SELECT 1, COALESCE(MAX(id), 0) FROM tasks")
            db.commit()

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
            elif key == "desktop_theme" and value not in ("fresh", "simple", "lively"):
                raise ValueError("Choose a supported desktop theme.")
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
            last_id = db.execute("SELECT last_id FROM task_sequence WHERE singleton=1").fetchone()[0]
            for asset, destination in paths:
                manifest = source == "ollama" and asset.path.startswith("manifests/")
                key = str(destination).casefold()
                existing = db.execute("SELECT * FROM tasks WHERE destination_key=?", (key,)).fetchone()
                if existing:
                    same_url = existing["url"] == asset.url
                    same_bytes = bool(asset.sha256) and existing["sha256"].lower() == asset.sha256.lower()
                    if str(destination) != existing["destination"] or not (same_url or same_bytes):
                        raise ValueError(f"Another resource already uses {destination}. Choose a different output folder.")
                    if existing["state"] == "deleting":
                        raise ValueError(f"Wait for task {existing['id']} to finish deleting.")
                    ids.append(existing["id"])
                    if manifest:
                        manifests.append(existing["id"])
                    if existing["state"] in {"paused", "failed"} or (
                            existing["state"] == "done" and not destination.is_file()):
                        db.execute("""UPDATE tasks SET state='queued', error='', updated=CURRENT_TIMESTAMP
                                      WHERE id=?""", (existing["id"],))
                    continue
                last_id += 1
                db.execute("""
                    INSERT INTO tasks (id,source,repo,path,url,destination,destination_key,size,sha256,
                                       total,state,batch,manifest,created)
                    VALUES (?,?,?,?,?,?,?,?,?,?,'queued',?,?,?)
                """, (last_id, source, repo, asset.path, asset.url, str(destination), key,
                      asset.size, asset.sha256, asset.size, batch, manifest, time.time()))
                ids.append(last_id)
                if manifest:
                    manifests.append(last_id)
            db.execute("UPDATE task_sequence SET last_id=? WHERE singleton=1", (last_id,))
            db.executemany("""DELETE FROM dependencies WHERE parent=? AND NOT EXISTS
                              (SELECT 1 FROM tasks WHERE id=dependencies.child)""",
                           [(manifest,) for manifest in manifests])
            db.executemany("INSERT OR IGNORE INTO dependencies VALUES (?,?)",
                           [(manifest, task) for manifest in manifests for task in ids if task not in manifests])
            db.commit()
        return ids

    def claim(self):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""UPDATE tasks SET state='failed', error='An Ollama blob download failed.',
                          updated=CURRENT_TIMESTAMP WHERE state='queued' AND manifest=1 AND EXISTS (
                          SELECT 1 FROM dependencies LEFT JOIN tasks AS blob ON blob.id=dependencies.child
                          WHERE dependencies.parent=tasks.id AND (blob.id IS NULL OR blob.state='failed'))""")
            row = db.execute("""SELECT * FROM tasks WHERE state='queued' AND (manifest=0 OR NOT EXISTS (
                    SELECT 1 FROM dependencies LEFT JOIN tasks AS blob ON blob.id=dependencies.child
                    WHERE dependencies.parent=tasks.id AND (blob.id IS NULL OR blob.state!='done')
                )) ORDER BY id LIMIT 1""").fetchone()
            if row:
                db.execute("DELETE FROM task_rates WHERE id=?", (row["id"],))
                db.execute("UPDATE tasks SET state='running', started=?, updated=CURRENT_TIMESTAMP WHERE id=?",
                           (time.time(), row["id"]))
            db.commit()
            return row

    def recover(self):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""UPDATE tasks SET state=CASE state WHEN 'pausing' THEN 'paused' ELSE 'queued' END,
                          elapsed=elapsed+COALESCE(MAX(0, CAST(strftime('%s',updated) AS REAL)-started),0),
                          started=NULL WHERE state IN ('running','pausing')""")
            for row in db.execute("SELECT * FROM tasks WHERE state='deleting'").fetchall():
                self._delete_after_transfer(db, row)
            db.commit()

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
            started = row.pop("started")
            seconds = row["elapsed"] + (max(0, now - started) if started is not None else 0)
            row["elapsed"] = int(seconds) if row["created"] is not None or seconds else None
            row.pop("delete_files")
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
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            if row and row["state"] == "deleting":
                self._delete_after_transfer(db, row)
            else:
                db.execute("""UPDATE tasks SET state=CASE state WHEN 'pausing' THEN 'paused' ELSE ? END,
                              error=?, updated=CURRENT_TIMESTAMP, started=NULL,
                              elapsed=elapsed+COALESCE(MAX(0, ?-started),0)
                              WHERE id=? AND state IN ('running','pausing')""",
                           (state, error, time.time(), task_id))
            db.commit()

    @staticmethod
    def _remove_files(row, original):
        destination = Path(row["destination"])
        if not destination.is_absolute() or destination.parent.resolve() != destination.parent:
            raise ValueError("The download directory has moved or is a symbolic link.")
        paths = partial_paths(destination)
        for path in (*paths, destination) if original else paths:
            path.unlink(missing_ok=True)

    def _delete_task(self, db, row, delete_files):
        task_id = row["id"]
        if delete_files:
            running_parent = db.execute("""SELECT 1 FROM dependencies JOIN tasks ON tasks.id=dependencies.parent
                                           WHERE dependencies.child=? AND tasks.state IN ('running','pausing')""",
                                        (task_id,)).fetchone()
            if running_parent:
                raise ValueError("This file is in use by an active Ollama download.")
            self._remove_files(row, original=True)
        db.execute("DELETE FROM dependencies WHERE parent=?", (task_id,))
        # A deleted unfinished blob still blocks its manifest. Re-enqueueing the manifest
        # with a fresh blob selection replaces these missing dependency references.
        if row["state"] == "done" and not delete_files:
            db.execute("DELETE FROM dependencies WHERE child=?", (task_id,))
        db.execute("DELETE FROM task_rates WHERE id=?", (task_id,))
        db.execute("DELETE FROM tasks WHERE id=?", (task_id,))

    def _delete_after_transfer(self, db, row):
        try:
            self._delete_task(db, row, bool(row["delete_files"]))
        except (OSError, ValueError) as error:
            db.execute("""UPDATE tasks SET state='failed', delete_files=0, error=?, started=NULL,
                          elapsed=elapsed+COALESCE(MAX(0, ?-started),0), updated=CURRENT_TIMESTAMP
                          WHERE id=?""", (str(error), time.time(), row["id"]))

    def control_tasks(self, action, ids, delete_files=False):
        eligible = {"pause": {"queued", "running"}, "resume": {"paused"},
                    "restart": {"failed"}, "delete": {"queued", "running", "pausing", "paused", "done", "failed"}}
        if action not in eligible:
            raise ValueError("Unknown download action.")
        changed, pending, errors = [], [], []
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for task_id in ids:
                row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
                if not row or row["state"] not in eligible[action]:
                    continue
                try:
                    if action == "delete":
                        if row["state"] in {"running", "pausing"}:
                            db.execute("""UPDATE tasks SET state='deleting', delete_files=?,
                                          updated=CURRENT_TIMESTAMP WHERE id=?""", (delete_files, task_id))
                            pending.append(task_id)
                        else:
                            self._delete_task(db, row, delete_files)
                    elif action == "pause":
                        next_state = "pausing" if row["state"] == "running" else "paused"
                        db.execute("UPDATE tasks SET state=?, updated=CURRENT_TIMESTAMP WHERE id=?",
                                   (next_state, task_id))
                    else:
                        if action == "restart":
                            self._remove_files(row, original=False)
                            db.execute("UPDATE tasks SET elapsed=0, received=0, total=size WHERE id=?", (task_id,))
                            db.execute("DELETE FROM task_rates WHERE id=?", (task_id,))
                        db.execute("UPDATE tasks SET state='queued', error='', updated=CURRENT_TIMESTAMP WHERE id=?",
                                   (task_id,))
                    changed.append(task_id)
                except (OSError, ValueError) as error:
                    errors.append({"id": task_id, "message": str(error)})
            db.commit()
        return {"changed": changed, "pending": pending, "errors": errors}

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
