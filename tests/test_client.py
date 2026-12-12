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
from tandem.worker import start_worker


class FileFixture(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "5")
        self.end_headers()
        self.wfile.write(b"hello")

    def log_message(self, *_):
        pass


class ClientTests(unittest.TestCase):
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
