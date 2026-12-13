import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from tandem.sources import Asset
from tandem.store import Store
from tandem.worker import instance_lock, start_worker


class FileFixture(BaseHTTPRequestHandler):
    def do_GET(self):
        gate = getattr(self.server, "release", None)
        if gate is not None:
            gate.wait()
        self.send_response(200)
        self.send_header("Content-Length", "5")
        self.end_headers()
        self.wfile.write(b"hello")

    def log_message(self, *_):
        pass


class ClientTests(unittest.TestCase):
    def test_worker_lock_reports_contention_and_can_be_reacquired(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "worker.lock"
            for existing in (b"", b"0"):
                lock_path.write_bytes(existing)
                with self.subTest(existing=existing):
                    with instance_lock(lock_path) as acquired:
                        self.assertTrue(acquired)
                        with instance_lock(lock_path) as contender:
                            self.assertFalse(contender)
                    with instance_lock(lock_path) as acquired:
                        self.assertTrue(acquired)

    def test_detached_worker_writes_download_and_client_sees_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            store = Store(home)
            server = ThreadingHTTPServer(("127.0.0.1", 0), FileFixture)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                [task] = store.enqueue("hf", "test/repo", home, [
                    Asset("file.txt", f"http://127.0.0.1:{server.server_port}/file", 5)])
                worker = start_worker(store, idle_seconds=1)
                try:
                    for _ in range(100):
                        if store.state(task) in {"done", "failed"}:
                            break
                        time.sleep(.05)
                    self.assertEqual((home / "file.txt").read_bytes(), b"hello")
                    command = [sys.executable, "-m", "tandem", "history", "--json"]
                    result = subprocess.run(command, check=True, capture_output=True, text=True,
                                            env=os.environ | {"TDM_HOME": tmp})
                    self.assertIn('"state": "done"', result.stdout)
                finally:
                    worker.wait(timeout=5)
            finally:
                server.shutdown()
                thread.join()
                server.server_close()


    @unittest.skipUnless(os.environ.get("TDM_TEST_ENGINE"), "requires a compiled tdm")
    def test_compiled_desktop_bridge_starts_a_detached_download(self):
        command = [os.environ["TDM_TEST_ENGINE"]]
        with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", 0), FileFixture) as server:
            home = Path(tmp)
            store = Store(home)
            server.release = threading.Event()
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                [task_id] = store.enqueue("hf", "test/repo", home, [
                    Asset("file.txt", f"http://127.0.0.1:{server.server_port}/file", 5)])
                env = os.environ | {"TDM_HOME": tmp}
                message = {"id": 1, "method": "tasks", "params": {}}
                result = subprocess.run([*command, "_desktop_api"], check=True, capture_output=True,
                                        input=json.dumps(message) + "\n", text=True, env=env, timeout=30)
                self.assertEqual(json.loads(result.stdout)["value"]["queue"][0]["id"], task_id)
                # Release the file only after the bridge has exited. Its worker must still be alive.
                server.release.set()
                until = time.monotonic() + 15
                while store.state(task_id) not in {"done", "failed"} and time.monotonic() < until:
                    time.sleep(0.05)
                self.assertEqual(store.state(task_id), "done", store.tasks())
                self.assertEqual((home / "file.txt").read_bytes(), b"hello")
            finally:
                server.release.set()
                server.shutdown()
                thread.join()
                until = time.monotonic() + 10
                while time.monotonic() < until:
                    with instance_lock(home / "worker.lock") as idle:
                        if idle:
                            break
                    time.sleep(0.1)

    @unittest.skipUnless(os.environ.get("TDM_TEST_ENGINE"), "requires a compiled tdm")
    def test_compiled_desktop_bridge_includes_each_language(self):
        command = [os.environ["TDM_TEST_ENGINE"], "_desktop_api"]
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            for language, label in (("zh-CN", "保存设置"), ("en", "Save settings")):
                with self.subTest(language=language):
                    store.configure({"language": language})
                    message = {"id": 1, "method": "localization", "params": {}}
                    result = subprocess.run(command, check=True, capture_output=True, encoding="utf-8",
                                            input=json.dumps(message) + "\n", env=os.environ | {"TDM_HOME": tmp},
                                            timeout=30)
                    localization = json.loads(result.stdout)["value"]
                    self.assertEqual(localization["language"], language)
                    self.assertEqual(localization["messages"]["settings_save"], label)
