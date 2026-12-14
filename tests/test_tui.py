import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from textual.widgets import Button, DataTable, Input, Label, Select, TabbedContent

from tandem.sources import Asset, Ref, Result
from tandem.store import Store
from tandem.tui import DeleteTask, FilePicker, TandemTUI, TaskMenu


class TerminalTests(unittest.IsolatedAsyncioTestCase):
    async def test_search_to_download_without_desktop(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "state")
            store.configure({"destination": str(Path(tmp) / "output")})
            app = TandemTUI(store)
            resource = Result("hf", "model", "test/repo", "Example", "https://huggingface.co/test/repo")
            file = Asset("README.md", "https://example.com/readme", 42)
            with patch("tandem.desktop_api.catalog_for") as catalog, \
                    patch("tandem.desktop_api.resolve_input", return_value=(Ref("hf", "model", "test/repo"), [file])), \
                    patch("tandem.service.start_worker"):
                catalog.return_value.search.return_value = ([resource], {})
                async with app.run_test(size=(110, 33)) as pilot:
                    app.query_one("#query", Input).value = "test/repo"
                    await pilot.press("enter")
                    await self.until(lambda: app.query_one("#results", DataTable).row_count == 1)
                    await pilot.press("enter")
                    await self.until(lambda: isinstance(app.screen, FilePicker))
                    await self.until(lambda: not app.screen.query_one("#queue-files", Button).disabled)
                    await pilot.click("#queue-files")
                    await self.until(lambda: not isinstance(app.screen, FilePicker) and
                                     app.query_one("#pages", TabbedContent).active == "queue")
                    self.assertEqual(store.tasks(history=False)[0]["path"], "README.md")

    async def test_language_switch_updates_both_clients_and_persists(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "state")
            app = TandemTUI(store)
            async with app.run_test(size=(110, 35)) as pilot:
                self.assertEqual(str(app.query_one("#search", Button).label), "搜索")
                query = app.query_one("#query", Input)
                query.value = "example/model"
                await pilot.click("#--content-tab-settings")
                self.assertEqual(app.query_one("#pages", TabbedContent).active, "settings")
                app.query_one("#language", Select).value = "en"
                app.query_one("#save", Button).press()
                await self.until(lambda: app.focused is not None and app.focused.id == "language")
                self.assertEqual(str(app.query_one("#search", Button).label), "Search")
                self.assertEqual(app.query_one("#query", Input).value, "example/model")
                self.assertEqual(app.query_one("#pages", TabbedContent).active, "settings")
                desktop = app.session.call("localization", {})
                self.assertEqual(desktop["language"], "en")
                self.assertEqual(desktop["messages"]["settings_save"], "Save settings")
                self.assertEqual(Store(Path(tmp) / "state").settings()["language"], "en")
                await pilot.press("ctrl+n")
                self.assertIsInstance(app.screen, FilePicker)
                self.assertEqual(str(app.screen.query_one("#picker-title", Label).render()), "Add download")

    async def test_task_menu_requires_confirmation_to_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            store = Store(home)
            [task] = store.enqueue("hf", "test/repo", home, [
                Asset("README.md", "https://example.com/readme", 5)])
            store.claim()
            store.finish(task, "done")
            original = home / "README.md"
            original.write_text("hello")
            app = TandemTUI(store)
            async with app.run_test(size=(110, 32)) as pilot:
                await pilot.click("#--content-tab-history")
                await app.update_tasks()
                await pilot.click("#history-actions")
                self.assertIsInstance(app.screen, TaskMenu)
                next(button for button in app.screen.query(Button) if button.name == "delete").press()
                await self.until(lambda: isinstance(app.screen, DeleteTask) and bool(app.screen.query("#delete-cancel")))
                app.screen.query_one("#delete-cancel", Button).press()
                await self.until(lambda: not isinstance(app.screen, DeleteTask))
                self.assertEqual(store.state(task), "done")
                await pilot.click("#history-actions")
                next(button for button in app.screen.query(Button) if button.name == "delete").press()
                await self.until(lambda: isinstance(app.screen, DeleteTask) and bool(app.screen.query("#delete-submit")))
                app.screen.query_one("#delete-submit", Button).press()
                await self.until(lambda: store.state(task) is None)
                self.assertEqual(original.read_text(), "hello")

    async def test_task_refresh_skips_a_detached_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = TandemTUI(Store(Path(tmp)))
            async with app.run_test() as pilot:
                await pilot.click("#--content-tab-history")
                self.assertEqual(app.query_one("#pages", TabbedContent).active, "history")
                await app.query_one("#history-table", DataTable).remove()
                await app.update_tasks()

    async def until(self, predicate):
        for _ in range(75):
            if predicate():
                return
            await asyncio.sleep(.025)
        self.fail("Timed out waiting for the terminal interface.")
