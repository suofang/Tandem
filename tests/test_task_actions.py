from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tandem.desktop_api import DesktopSession
from tandem.sources import Asset
from tandem.store import Store


class TaskActionsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))
        self.session = DesktopSession(self.store)

    def add(self, name):
        return self.store.enqueue("hf", "test/model", self.store.home,
                                  [Asset(name, f"https://example.com/{name}", 10)])[0]

    def test_batch_targets_and_duration(self):
        one, two = self.add("one"), self.add("two")
        with patch("tandem.store.time.time", return_value=100):
            self.store.claim()
        with patch("tandem.store.time.time", return_value=106):
            row = self.session.call("tasks", {"history": True})["queue"][1]
            self.assertEqual(row["elapsed"], 6)
            self.assertIsNotNone(row["created"])
            result = self.session.call("task_batch", {"action": "pause", "ids": [one]})
            self.assertEqual(result["changed"], [one])
            self.store.finish(one, "paused")
        self.assertEqual(self.store.state(two), "queued")
        self.assertEqual(self.store.tasks(ids=[one])[0]["elapsed"], 6)
        targets = self.session.call("task_targets", {"ids": [two, one], "field": "url"})
        self.assertEqual(targets, ["https://example.com/two", "https://example.com/one"])

    def test_source_pages_are_catalog_links_without_download_parameters(self):
        cases = [
            ("hf", "org/ds", "https://huggingface.co/datasets/org/ds/resolve/main/data?token=test",
             "https://huggingface.co/datasets/org/ds"),
            ("hf", "org/model", "https://huggingface.co/org/model/resolve/main/model", "https://huggingface.co/org/model"),
            ("ms", "org/ds", "https://modelscope.cn/datasets/org/ds/resolve/master/data",
             "https://modelscope.cn/datasets/org/ds"),
            ("civitai", "123", "https://civitai.com/api/download/models/456?token=test", "https://civitai.com/models/123"),
            ("civitai", "A model", "https://civitai.com/api/download/models/456",
             "https://civitai.com/search/models?query=A+model"),
            ("ollama", "llama", "https://registry.ollama.ai/v2/library/llama/blobs/sha256:abc", "https://ollama.com/library/llama"),
            ("kaggle", "owner/dataset", "https://www.kaggle.com/api/v1/datasets/download/owner/dataset",
             "https://www.kaggle.com/datasets/owner/dataset"),
        ]
        ids = []
        for index, (source, repo, url, _) in enumerate(cases):
            ids.extend(self.store.enqueue(source, repo, self.store.home, [Asset(str(index), url, 10)]))
        self.assertEqual(self.session.call("task_targets", {"ids": ids, "field": "source_page"}),
                         [case[-1] for case in cases])

    def test_active_deletion_waits_for_worker_and_ids_are_never_reused(self):
        task = self.add("one")
        self.store.claim()
        file = self.store.home / "one"
        part = file.with_suffix(".tdm-part")
        file.write_text("original")
        part.write_text("partial")
        self.store.control_tasks("delete", [task], delete_files=True)
        self.assertEqual(self.store.state(task), "deleting")
        self.assertTrue(file.exists() and part.exists())
        self.store.finish(task, "paused")
        self.assertIsNone(self.store.state(task))
        self.assertFalse(file.exists() or part.exists())
        self.assertGreater(self.add("one"), task)

    def test_delete_record_keeps_files_and_redownload_discards_partial(self):
        task = self.add("one")
        original = self.store.home / "one"
        partial = original.with_suffix(".tdm-part")
        partial.write_text("partial")
        self.store.claim()
        self.store.finish(task, "failed")
        with patch("tandem.desktop_api.start_worker"):
            self.session.call("task_batch", {"action": "restart", "ids": [task]})
        self.assertFalse(partial.exists())
        self.assertEqual(self.store.state(task), "queued")
        original.write_text("keep")
        self.store.control_tasks("delete", [task])
        self.assertEqual(original.read_text(), "keep")

    def test_missing_blob_does_not_unblock_its_manifest(self):
        blob = Asset("blobs/test", "https://example.com/blob", 10)
        manifest = Asset("manifests/test", "https://example.com/manifest", 10)
        child, parent = self.store.enqueue("ollama", "test/model", self.store.home, [blob, manifest])
        self.store.control_tasks("delete", [child])
        self.assertIsNone(self.store.claim())
        self.assertEqual(self.store.state(parent), "failed")
        fresh_child, same_parent = self.store.enqueue("ollama", "test/model", self.store.home, [blob, manifest])
        self.assertEqual(parent, same_parent)
        self.assertEqual(self.store.claim()["id"], fresh_child)
        self.store.finish(fresh_child, "done")
        self.assertEqual(self.store.claim()["id"], parent)

    def test_failed_file_cleanup_keeps_the_task(self):
        task = self.add("one")
        (self.store.home / "one").mkdir()
        result = self.store.control_tasks("delete", [task], delete_files=True)
        self.assertEqual(result["changed"], [])
        self.assertEqual(result["errors"][0]["id"], task)
        self.assertEqual(self.store.state(task), "queued")
