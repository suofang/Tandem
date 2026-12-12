import unittest
from email.message import Message
from unittest.mock import patch

from tandem.network import Network
from tandem.service import resolve_input
from tandem.sources import Asset, Catalog, Ref, Result, identify


class Stub:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.urls = []

    def json(self, url, payload=None, method=None):
        self.urls.append((url, payload, method))
        return next(self.replies), Message()

    def text(self, url):
        self.urls.append((url, None, None))
        return next(self.replies)


class SourceTests(unittest.TestCase):
    def test_hf_keeps_paths_and_pins_commit(self):
        net = Stub([{"sha": "abc123"}, [
            {"type": "directory", "path": "folder"},
            {"type": "file", "path": "folder/weights.bin", "size": 32, "lfs": {"oid": "abc"}},
            {"type": "file", "path": "readme.md", "size": 2},
        ]])
        assets = Catalog(net).resolve(Ref("hf", "model", "org/repo", path="folder"))
        self.assertEqual([a.path for a in assets], ["folder/weights.bin"])
        self.assertIn("/resolve/abc123/folder/weights.bin", assets[0].url)

    def test_copied_short_name_resolves_with_selected_source(self):
        class ShortNameCatalog:
            def search(self, query, source, kind, limit):
                return [Result("ms", "dataset", "org/Iris", "Iris", "https://example.com")], {}

            def resolve(self, ref, pattern):
                return [Asset("iris.csv", "https://example.com/iris.csv")]

        ref, files = resolve_input(ShortNameCatalog(), "Iris", "ms", "dataset")
        self.assertEqual(ref.name, "org/Iris")
        self.assertEqual(files[0].path, "iris.csv")

    def test_civitai_numeric_model_and_specific_version(self):
        ref = identify("https://civitai.com/models/5/demo?modelVersionId=17", "", "")
        net = Stub([{"files": [{"name": "model.safetensors", "downloadUrl":
                                "https://civitai.com/api/download/models/17"}]}])
        files = Catalog(net).resolve(ref)
        self.assertEqual(files[0].path, "model.safetensors")
        self.assertIn("/model-versions/17", net.urls[0][0])

    def test_ollama_includes_manifest_and_checks_blobs(self):
        net = Stub([{"config": {"digest": "sha256:" + "a" * 64, "size": 100}, "layers": [
            {"digest": "sha256:" + "b" * 64, "size": 200}]}])
        files = Catalog(net).resolve(identify("ollama:tinyllama:latest", "", ""))
        self.assertEqual(files[-1].path, "manifests/registry.ollama.ai/library/tinyllama/latest")
        self.assertEqual(files[0].sha256, "a" * 64)

    def test_modelscope_dataset_tree(self):
        net = Stub([{"Code": 200, "Data": {"Files": [{"Type": "blob", "Path": "x.json", "Size": 8}]}}])
        [file] = Catalog(net).resolve(Ref("ms", "dataset", "org/repo"))
        self.assertTrue(file.url.endswith("/datasets/org/repo/resolve/master/x.json"))

    def test_modelscope_dataset_paginates(self):
        first = {"Code": 200, "Data": {"Files": [{"Type": "tree", "Path": "folder"}], "TotalCount": 2}}
        last = {"Code": 200, "Data": {"Files": [{"Type": "blob", "Path": "folder/x", "Size": 3}],
                                      "TotalCount": 2}}
        net = Stub([first, last])
        [file] = Catalog(net).resolve(Ref("ms", "dataset", "org/repo"))
        self.assertEqual(file.path, "folder/x")
        self.assertIn("PageNumber=2", net.urls[-1][0])

    @patch.dict("os.environ", {"HF_TOKEN": "test-value"})
    def test_authenticated_hf_request_bypasses_mirror(self):
        routes = list(Network({"region": "cn"}).routes("https://huggingface.co/api/models"))
        self.assertEqual(len(routes), 1)
        self.assertEqual(routes[0][2], "test-value")

    @patch.dict("os.environ", {"HF_TOKEN": ""})
    def test_cn_route_tries_mirror_then_origin(self):
        routes = list(Network({"region": "cn"}).routes("https://huggingface.co/api/models"))
        self.assertEqual([route[1] for route in routes], [
            "https://hf-mirror.com/api/models", "https://huggingface.co/api/models"])
