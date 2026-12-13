import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tandem.desktop_api import DesktopSession
from tandem.network import Network
from tandem.sources import Asset, Catalog, Result, filter_assets, glob_pattern
from tandem.store import Store


class FeatureTests(unittest.TestCase):
    def test_globs_match_nested_basenames_and_honor_path_separators(self):
        paths = ["README.md", "a/model.safetensors", "data/train.parquet",
                 "data/a/train.parquet", "data/b/val-1.json", "data/b/val-12.json"]
        assets = [Asset(path, "") for path in paths]
        for pattern, expected in (
            ("*.safetensors", paths[1:2]),
            ("data/*.parquet", paths[2:3]),
            ("data/**/*.parquet", paths[2:4]),
            ("data/**/val-?.json", paths[4:5]),
            ("README.md", paths[:1]),
        ):
            with self.subTest(pattern=pattern):
                self.assertEqual([a.path for a in filter_assets(assets, glob_pattern(pattern))], expected)

    def test_single_source_keeps_model_hits_when_dataset_request_fails(self):
        catalog = Catalog()
        match = Result("hf", "model", "org/abliterated", "abliterated", "https://huggingface.co/org/abliterated")

        def request(source, text, kind, limit):
            self.assertEqual((source, text), ("hf", "abliterated"))
            if kind == "model":
                return [match]
            raise OSError("temporarily unavailable")

        with patch.object(catalog, "search_source", side_effect=request):
            results, errors = catalog.search("abliterated", "hf")
        self.assertEqual(results, [match])
        self.assertIn("dataset", errors["hf"])

    def test_proxy_switch_migrates_existing_address_and_preserves_it_when_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            with store.connect() as db:
                db.execute("INSERT INTO settings VALUES (?, ?)", ("proxy", json.dumps("http://localhost:7890")))
            self.assertTrue(store.settings()["proxy_enabled"])
            store.configure({"proxy_enabled": False})
            self.assertEqual(store.settings()["proxy"], "http://localhost:7890")
            self.assertIsNone(Network(store.settings()).proxied)
            store.configure({"proxy_enabled": True})
            self.assertIsNotNone(Network(store.settings()).proxied)

    @patch.dict("os.environ", {"HF_TOKEN": ""})
    def test_mirrors_follow_config_order_before_origin(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            store.configure({"hf_mirror": " https://first.example/, https://next.example , https://first.example ",
                             "region": "cn"})
            network = Network(store.settings())
            urls = [url for _, url, _ in network.routes("https://huggingface.co/api/models?q=term")]
            self.assertEqual(urls, ["https://first.example/api/models?q=term",
                                    "https://next.example/api/models?q=term",
                                    "https://huggingface.co/api/models?q=term"])
            with self.assertRaises(ValueError):
                store.configure({"hf_mirror": "https://first.example, http://untrusted.example"})

    def test_task_speed_eta_and_history_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            store = Store(home)
            [task_id] = store.enqueue("hf", "org/model", home, [
                Asset("folder/model.bin", "https://huggingface.co/file", 200)])
            store.claim()
            with patch("tandem.store.time.time", return_value=100):
                store.progress(task_id, 80, 200, 20)
                row = DesktopSession(store).call("tasks", {})["queue"][0]
                self.assertEqual((row["speed"], row["eta"]), (20, 6))
            with patch("tandem.store.time.time", return_value=106):
                row = store.tasks()[0]
                self.assertIsNone(row["speed"])
                self.assertIsNone(row["eta"])
            self.assertRaises(ValueError, DesktopSession(store).call, "history_path", {"id": task_id})
            store.finish(task_id, "done")
            self.assertEqual(DesktopSession(store).call("history_path", {"id": task_id}),
                             str(home.resolve() / "folder" / "model.bin"))
