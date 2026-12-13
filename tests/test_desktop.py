import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tandem.desktop_api import DesktopSession
from tandem.sources import Asset, Ref
from tandem.store import Store


class DesktopTests(unittest.TestCase):
    def test_visual_session_can_preview_and_queue_only_selected_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = Store(root / "state")
            desktop = DesktopSession(store)
            files = [Asset("README.md", "https://example.com/readme", 123),
                     Asset("weights.bin", "https://example.com/weights", 456)]
            with patch("tandem.desktop_api.resolve_input", return_value=(Ref("hf", "model", "org/repo"), files)), \
                    patch("tandem.service.start_worker"):
                preview = desktop.call("resolve", {"reference": "hf:org/repo"})
                self.assertEqual(preview["files"][1], {"path": "weights.bin", "size": 456})
                queued = desktop.call("enqueue", {"preview": preview["id"], "indices": [1],
                                                  "destination": str(root / "downloads")})
                [row] = desktop.call("tasks", {})["queue"]
                self.assertEqual((row["id"], row["path"]), (queued["ids"][0], "weights.bin"))
                self.assertNotIn("url", row)

    def test_engine_stdio_uses_same_store_and_replies_by_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            payload = {"id": "first", "method": "settings", "params": {}}
            result = subprocess.run([sys.executable, "-m", "tandem", "_desktop_api"],
                                    input=json.dumps(payload) + "\n", capture_output=True, text=True,
                                    env=os.environ | {"TDM_HOME": tmp}, check=True)
            answer = json.loads(result.stdout)
            self.assertEqual(answer["id"], "first")
            self.assertEqual(answer["value"], Store(Path(tmp)).settings())

    def test_language_resources_match_and_settings_reject_unknown_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            desktop = DesktopSession(store)
            chinese = desktop.call("localization", {})
            with self.assertRaises(ValueError):
                store.configure({"language": "../outside"})
            self.assertEqual(chinese["language"], "zh-CN")
            desktop.call("configure", {"settings": {"language": "en"}})
            english = desktop.call("localization", {})
            self.assertEqual(chinese["messages"].keys(), english["messages"].keys())
            self.assertEqual(english["language"], "en")
            self.assertEqual(english["messages"]["direct"], "Add download")

    def test_desktop_theme_defaults_validates_and_persists_independently(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            desktop = DesktopSession(Store(home))
            self.assertEqual(desktop.call("settings_defaults", {})["desktop_theme"], "lively")
            self.assertEqual(desktop.call("settings", {})["desktop_theme"], "lively")
            for theme in ("lively", "simple", "fresh"):
                result = desktop.call("configure", {"settings": {"desktop_theme": theme}})
                self.assertEqual(result["desktop_theme"], theme)
                self.assertEqual(Store(home).settings()["desktop_theme"], theme)
            with self.assertRaises(ValueError):
                desktop.call("configure", {"settings": {"desktop_theme": "unknown"}})
            self.assertEqual(Store(home).settings()["desktop_theme"], "fresh")
