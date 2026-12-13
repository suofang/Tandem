"""Detached download service shared by the desktop and CLI."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import http.client
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError

from .credentials import CredentialVault
from .network import Network, RETRIABLE
from .sources import Asset
from .store import Store
from .transfer import Paused, download

_children = []


@contextmanager
def instance_lock(path):
    with path.open("a+b") as file:
        file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                # Windows can lock a byte beyond EOF. Reading it can fail while another worker owns the lock.
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True


def start_worker(store, idle_seconds=8):
    compiled = globals().get("__compiled__")
    if compiled:
        launcher = compiled.original_argv0 or sys.argv[0]
        command = [shutil.which(launcher) or str(Path(launcher).resolve())]
    else:
        command = [sys.executable, "-m", "tandem"]
    options = ({"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
               if os.name == "nt" else {"start_new_session": True})
    environment = os.environ | {"TDM_HOME": str(store.home)}
    if compiled:
        # The detached worker starts its own onefile bootstrap and extraction.
        environment.pop("NUITKA_ONEFILE_PARENT", None)
    process = subprocess.Popen([*command, "_worker", str(idle_seconds)],
                               env=environment,
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               **options)
    _children[:] = [child for child in _children if child.poll() is None]
    _children.append(process)
    return process


def transfer_task(store, row):
    task = row["id"]
    asset = Asset(row["path"], row["url"], row["size"], row["sha256"])
    network = Network(store.settings(), CredentialVault(store.home))
    last_sample = None

    def active():
        return store.state(task) == "running"

    def record(received, total):
        nonlocal last_sample
        now = time.monotonic()
        if last_sample is None:
            store.progress(task, received, total)
            last_sample = (now, received, 0)
            return
        previous_time, previous_bytes, previous_speed = last_sample
        elapsed = now - previous_time
        if elapsed >= 0.25 or received == total:
            speed = max(received - previous_bytes, 0) / elapsed if elapsed > 0 else 0
            speed = (speed + previous_speed) / 2 if speed and previous_speed else speed or previous_speed
            store.progress(task, received, total, speed)
            last_sample = (now, received, speed)

    for attempt in range(3):
        last_sample = None
        try:
            download(asset, Path(row["destination"]), network, record, active)
            store.finish(task, "done")
            return
        except Paused:
            store.finish(task, "paused")
            return
        except (OSError, ValueError, http.client.HTTPException) as error:
            transient = isinstance(error, (URLError, TimeoutError, ConnectionError, http.client.HTTPException))
            if isinstance(error, HTTPError):
                transient = error.code in RETRIABLE
            if type(error) is OSError and not error.errno:
                transient = True
            if not transient or attempt == 2 or not active():
                store.finish(task, "failed", str(error))
                return
            time.sleep(1 + attempt)


def work(store, idle_seconds=8):
    with instance_lock(store.home / "worker.lock") as acquired:
        if not acquired:
            return
        store.recover()
        with ThreadPoolExecutor(max_workers=16) as pool:
            pending = {}
            idle_since = time.monotonic()
            while True:
                for future, task_id in list(pending.items()):
                    if future.done():
                        del pending[future]
                        error = future.exception()
                        if error:
                            store.finish(task_id, "failed", str(error))
                capacity = store.settings()["workers"] - len(pending)
                for _ in range(capacity):
                    row = store.claim()
                    if row is None:
                        break
                    pending[pool.submit(transfer_task, store, row)] = row["id"]
                if pending:
                    idle_since = time.monotonic()
                elif time.monotonic() - idle_since >= idle_seconds:
                    return
                time.sleep(0.20)
