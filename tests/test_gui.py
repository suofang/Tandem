import tempfile
import time
import tkinter as tk
from pathlib import Path
import unittest
from unittest.mock import patch

from tandem.gui import App
from tandem.sources import Asset, Ref, Result
from tandem.store import Store


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


class GUItests(unittest.TestCase):
    def test_search_reviews_files_and_opens_the_shared_queue(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No desktop display: {error}")
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        store = Store(Path(workspace.name))
        store.configure({"destination": str(Path(workspace.name) / "files")})
        app = App(root, store)
        self.addCleanup(app.close)
        result = Result("hf", "model", "test/repo", "Test repo", "https://huggingface.co/test/repo")
        file = Asset("README.md", "https://example.com/file", 42)
        with patch("tandem.gui.catalog_for") as catalog, patch("tandem.gui.resolve_input") as resolve, \
                patch("tandem.service.start_worker"):
            catalog.return_value.search.return_value = ([result], {})
            resolve.return_value = (Ref("hf", "model", "test/repo"), [file])
            app.query.set("Test repo")
            app.search()
            self.update_until(root, lambda: bool(app.result_table.get_children()))
            app.result_table.selection_set("0")
            app.review_selected()

            def download_button():
                return next((widget for widget in descendants(root)
                             if isinstance(widget, tk.ttk.Button)
                             and widget.cget("text") == "下载所选"
                             and str(widget.cget("state")) == "normal"), None)

            self.update_until(root, download_button)
            download_button().invoke()
            self.assertEqual(app.current, "queue")
            [row] = store.tasks(history=False)
            self.assertEqual((row["path"], row["state"]), ("README.md", "queued"))

    def update_until(self, root, condition):
        for _ in range(150):
            root.update()
            if condition():
                return
            time.sleep(.01)
        self.fail("Timed out waiting for GUI event")
