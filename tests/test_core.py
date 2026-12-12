import hashlib
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from tandem.transfer import download, safe_path
from tandem.sources import Asset, filter_assets, identify
from tandem.store import Store


class Fixture(BaseHTTPRequestHandler):
    data = b"abcdefghij" * 1024
    ranges = []

    def do_GET(self):
        request_range = self.headers.get("Range")
        self.ranges.append(request_range)
        start = int(request_range[6:-1]) if request_range else 0
        self.send_response(206 if request_range else 200)
        self.send_header("ETag", '"test-version"')
        self.send_header("Content-Length", str(len(self.data) - start))
        if request_range:
            self.send_header("Content-Range", f"bytes {start}-{len(self.data)-1}/{len(self.data)}")
        self.end_headers()
        self.wfile.write(self.data[start:])

    def log_message(self, *_):
        pass


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_download_resumes_and_checks_digest(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        asset = Asset("files/model", f"http://127.0.0.1:{server.server_port}/model",
                      len(Fixture.data), hashlib.sha256(Fixture.data).hexdigest())
        destination = self.root / asset.path
        destination.parent.mkdir()
        destination.with_name("model.tmu-part").write_bytes(Fixture.data[:900])
        download(asset, destination)
        self.assertEqual(destination.read_bytes(), Fixture.data)
        self.assertIn("bytes=900-", Fixture.ranges)

    def test_rejects_paths_outside_destination(self):
        for path in ("../model", "/model", "nested/../../model", "C:/model", "x\\model", "NUL.bin"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                safe_path(self.root, path)

    def test_filters_relative_repository_paths(self):
        assets = [Asset("data/train.parquet", "https://example.com/train"),
                  Asset("README.md", "https://example.com/readme")]
        self.assertEqual(filter_assets(assets, r"^data/.*\.parquet$"), assets[:1])

    def test_url_sets_dataset_and_directory(self):
        ref = identify("https://huggingface.co/datasets/org/repo/tree/main/train", "", "")
        self.assertEqual((ref.source, ref.kind, ref.name, ref.revision, ref.path),
                         ("hf", "dataset", "org/repo", "main", "train"))

    def test_queue_updates_are_shared(self):
        store = Store(self.root)
        peer = Store(self.root)
        [task_id] = store.enqueue("hf", "example/model", self.root, [Asset("x", "https://example.com/x")])
        self.assertEqual(peer.claim()["id"], task_id)
        self.assertIsNone(store.claim())
        store.pause(task_id)
        peer.finish(task_id, "done")
        self.assertEqual(store.tasks()[0]["state"], "paused")
        store.resume(task_id)
        self.assertEqual(peer.claim()["id"], task_id)
