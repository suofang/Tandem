"""Interactive terminal client for Tandem."""

import asyncio
import os
from pathlib import Path
import subprocess
import sys

from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (Button, Checkbox, DataTable, Footer, Header, Input, Label, Select,
                             Static, TabbedContent, TabPane, Tree)

from .credentials import TOKEN_VARIABLES
from .desktop_api import DesktopSession
from .service import size_text
from .sources import CAPABILITIES, SOURCES
from .store import Store
from .worker import start_worker

SOURCE_OPTIONS = [("All sources", ""), *[(name, key) for key, name in SOURCES.items()]]
KIND_OPTIONS = [("All resources", ""), ("Models", "model"), ("Datasets", "dataset")]


class FilePicker(ModalScreen):
    BINDINGS = [("escape", "dismiss", "Close")]
    CSS = """
    FilePicker { align: center middle; background: $background 75%; }
    #picker { width: 90%; height: 90%; padding: 1 2; border: round $accent; background: $surface; }
    #picker-title { text-style: bold; margin-bottom: 1; }
    #picker-source > Select, #picker-filters > Input { width: 1fr; }
    #picker-files { height: 1fr; margin: 1 0; }
    #picker-actions { height: 3; align: right middle; }
    #picker-status { width: 1fr; padding: 1 0; }
    """

    def __init__(self, session, result=None):
        super().__init__()
        self.session = session
        self.result = result or {}
        self.preview = None
        self.selected = set()
        self.file_nodes = []

    def compose(self) -> ComposeResult:
        with Vertical(id="picker"):
            yield Label(Text(self.result.get("name", "Direct download")), id="picker-title")
            yield Input(self.result.get("name", ""), placeholder="Repository ID, URL or Ollama tag", id="reference")
            with Horizontal(id="picker-source"):
                yield Select(SOURCE_OPTIONS, value=self.result.get("source", ""), allow_blank=False, id="picker-provider")
                yield Select(KIND_OPTIONS, value=self.result.get("kind", ""), allow_blank=False, id="picker-kind")
            with Horizontal(id="picker-filters"):
                yield Input(placeholder="Revision / tag", id="picker-revision")
                yield Input(placeholder="Wildcard, e.g. *.safetensors", id="picker-pattern")
                yield Button("Read files", id="read-files")
            yield Label("Examples: *.safetensors · data/**/*.parquet · Enter to select")
            yield Tree("Files", id="picker-files")
            yield Input(self.session.store.settings()["destination"], placeholder="Save to", id="picker-destination")
            yield Checkbox("Save directly in this directory", id="picker-flat")
            with Horizontal(id="picker-actions"):
                yield Static("", id="picker-status", markup=False)
                yield Button("Queue files", variant="primary", id="queue-files", disabled=True)

    def on_mount(self):
        self.query_one("#picker-files", Tree).show_root = False
        if self.result:
            self.run_worker(self.read_files(), group="files", exclusive=True)

    async def read_files(self):
        self.preview = None
        files = self.query_one("#picker-files", Tree)
        files.clear()
        files.root.expand()
        self.file_nodes.clear()
        self.selected.clear()
        status = self.query_one("#picker-status", Static)
        status.update("Reading repository…")
        read = self.query_one("#read-files", Button)
        read.disabled = True
        self.query_one("#queue-files", Button).disabled = True
        values = {
            "reference": self.query_one("#reference", Input).value,
            "source": self.query_one("#picker-provider", Select).value,
            "kind": self.query_one("#picker-kind", Select).value,
            "revision": self.query_one("#picker-revision", Input).value,
            "pattern": self.query_one("#picker-pattern", Input).value
        }
        try:
            self.preview = await asyncio.to_thread(self.session.call, "resolve", values)
            assets = self.preview["files"]
            self.selected = set(range(len(assets)))
            directories = {}
            for index, row in enumerate(assets):
                segments = row["path"].split("/")
                parent = files.root
                folder = ""
                for name in segments[:-1]:
                    folder += name + "/"
                    if folder not in directories:
                        child = parent.add("", (name, []))
                        directories[folder] = child
                        self.file_nodes.append(child)
                    parent = directories[folder]
                    parent.data[1].append(index)
                child = parent.add_leaf("", (f"{segments[-1]}    {size_text(row['size'])}", [index]))
                self.file_nodes.append(child)
            self.update_file_marks()
        except (OSError, ValueError, KeyError) as error:
            status.update(str(error))
        finally:
            read.disabled = False

    def update_file_marks(self):
        for node in self.file_nodes:
            label, indices = node.data
            count = sum(index in self.selected for index in indices)
            mark = "✓" if count == len(indices) else "–" if count else " "
            node.set_label(Text(f"[{mark}] {label}"))
        self.query_one("#picker-status", Static).update(f"{len(self.selected)} selected")
        self.query_one("#queue-files", Button).disabled = not self.selected

    def on_tree_node_selected(self, event):
        if event.node.data is None:
            return
        indices = set(event.node.data[1])
        if indices <= self.selected:
            self.selected.difference_update(indices)
        else:
            self.selected.update(indices)
        self.update_file_marks()

    async def on_button_pressed(self, event):
        if event.button.id == "read-files":
            self.run_worker(self.read_files(), group="files", exclusive=True)
        elif event.button.id == "queue-files":
            values = {
                "preview": self.preview["id"],
                "indices": sorted(self.selected),
                "destination": self.query_one("#picker-destination", Input).value,
                "flat": self.query_one("#picker-flat", Checkbox).value
            }
            event.button.disabled = True
            try:
                result = await asyncio.to_thread(self.session.call, "enqueue", values)
                self.dismiss(result["ids"])
            except (OSError, ValueError, KeyError) as error:
                self.query_one("#picker-status", Static).update(str(error))
                event.button.disabled = False


class TandemTUI(App):
    TITLE = "Tandem"
    BINDINGS = [("ctrl+q", "quit", "Quit"), ("ctrl+n", "direct", "Direct download"),
                ("ctrl+f", "focus_search", "Search")]
    CSS = """
    Screen { layout: vertical; }
    TabbedContent, DataTable { height: 1fr; }
    TabPane { padding: 1 2; }
    Horizontal { height: auto; }
    #search-bar > Input { width: 1fr; }
    #search-bar > Select { width: 21; }
    .status { height: auto; min-height: 1; color: $text-muted; margin: 1 0; }
    .task-buttons { height: 3; }
    .task-buttons > Button { margin-right: 1; }
    #settings-fields { height: 1fr; }
    #settings-fields > Label { color: $text-muted; margin: 1 0 0 0; }
    #settings-fields > Button { margin-top: 1; }
    """

    def __init__(self, store=None):
        super().__init__()
        self.session = DesktopSession(store or Store())
        self.results = []
        self.tables = {"queue": [], "history": []}
        self.task_snapshot = None
        self.theme = "textual-light"

    def compose(self) -> ComposeResult:
        yield Header()
        with TabbedContent(initial="discover", id="pages"):
            with TabPane("Resources", id="discover"):
                with Horizontal(id="search-bar"):
                    yield Input(placeholder="Search models or datasets", id="query")
                    yield Select(SOURCE_OPTIONS, value="", allow_blank=False, id="provider")
                with Horizontal():
                    yield Select(KIND_OPTIONS, value="", allow_blank=False, id="kind")
                    yield Button("Search", variant="primary", id="search")
                    yield Button("Direct download", id="direct")
                yield Static("Search by keyword, or open a known repository.", classes="status",
                             id="search-status", markup=False)
                yield DataTable(id="results", cursor_type="row")
            with TabPane("Queue", id="queue"):
                yield Static("", classes="status", id="queue-status", markup=False)
                yield DataTable(id="queue-table", cursor_type="row")
                with Horizontal(classes="task-buttons"):
                    yield Button("Pause selected", id="pause")
                    yield Button("Resume selected", id="resume", variant="primary")
            with TabPane("History", id="history"):
                yield DataTable(id="history-table", cursor_type="row")
                with Horizontal(classes="task-buttons"):
                    yield Button("Retry selected", id="retry")
                    yield Button("Copy path", id="copy-path")
                    yield Button("Open folder", id="open-folder")
            with TabPane("Settings", id="settings"):
                with VerticalScroll(id="settings-fields"):
                    options = self.session.store.settings()
                    yield Label("Default destination")
                    yield Input(str(options["destination"]), placeholder="~/Downloads/Tandem", id="destination")
                    yield Label("Parallel downloads (1–16, e.g. 4)")
                    yield Input(str(options["workers"]), type="integer", id="workers")
                    yield Label("Region routing, e.g. China mirror first")
                    yield Select([("Automatic", "auto"), ("China mirror first", "cn"), ("Global", "global")],
                                 value=options["region"], allow_blank=False, id="region")
                    yield Checkbox("Enable HTTP(S) proxy", value=options["proxy_enabled"], id="proxy-enabled")
                    examples = {"proxy": "http://127.0.0.1:7890", "hf_mirror": "https://hf-mirror.com, https://hf-mirror.example",
                                "civitai_mirror": "https://civitai-mirror.example, https://civitai-backup.example",
                                "ollama_mirror": "https://ollama-mirror.example, https://ollama-backup.example"}
                    for field, caption in {
                        "proxy": "HTTP(S) proxy", "hf_mirror": "Hugging Face mirror",
                        "civitai_mirror": "Civitai mirror", "ollama_mirror": "Ollama mirror"
                    }.items():
                        yield Label(f"{caption} (e.g. {examples[field]})")
                        yield Input(options[field], id=field, password=field == "proxy",
                                    disabled=field == "proxy" and not options["proxy_enabled"])
                    yield Button("Save settings", id="save", variant="primary")
                    yield Label("Download-site access tokens")
                    yield Select([(SOURCES[key], key) for key in TOKEN_VARIABLES],
                                 value="hf", allow_blank=False, id="auth-source")
                    yield Input(placeholder="Access token, e.g. hf_…", id="auth-token", password=True)
                    with Horizontal(classes="task-buttons"):
                        yield Button("Save token", id="auth-set")
                        yield Button("Remove token", id="auth-remove")
        yield Footer()

    def on_mount(self):
        self.query_one("#results", DataTable).add_columns("Name", "Repository", "Source", "Type")
        for page in self.tables:
            table = self.query_one(f"#{page}-table", DataTable)
            table.add_columns("ID", "File", "State", "Progress")
            if page == "queue":
                table.add_columns("Speed", "ETA")
        if any(row["state"] in {"queued", "running", "pausing"} for row in self.session.store.tasks(history=False)):
            start_worker(self.session.store)
        self.set_interval(1, self.update_tasks)
        self.query_one("#query", Input).focus()

    async def search(self):
        input_widget = self.query_one("#query", Input)
        query = input_widget.value.strip()
        if not query:
            input_widget.focus()
            return
        status = self.query_one("#search-status", Static)
        status.update("Searching…")
        try:
            provider = self.query_one("#provider", Select).value
            kind = self.query_one("#kind", Select)
            if provider and kind.value and kind.value not in CAPABILITIES[provider]:
                kind.value = ""
            result = await asyncio.to_thread(self.session.call, "search", {
                "query": query, "source": provider, "kind": kind.value
            })
            self.results = result["results"]
            table = self.query_one("#results", DataTable)
            table.clear()
            for row in self.results:
                table.add_row(Text(row["title"]), Text(row["name"]), SOURCES[row["source"]], row["kind"])
            errors = ", ".join(SOURCES[key] for key in result["errors"])
            status.update(f"{len(self.results)} results" + (f"  ·  Unavailable: {errors}" if errors else ""))
            if self.results:
                table.focus()
        except (OSError, ValueError, KeyError) as error:
            status.update(str(error))

    def on_input_submitted(self, event):
        if event.input.id == "query":
            self.run_worker(self.search(), group="search", exclusive=True)

    def on_data_table_row_selected(self, event):
        if event.data_table.id == "results" and self.results:
            self.open_picker(self.results[event.cursor_row])

    def open_picker(self, resource=None):
        def queued(ids):
            if ids:
                self.query_one("#pages", TabbedContent).active = "queue"
                self.notify(f"Queued {len(ids)} file(s)")
        self.push_screen(FilePicker(self.session, resource), queued)

    def action_direct(self):
        self.open_picker()

    def action_focus_search(self):
        self.query_one("#pages", TabbedContent).active = "discover"
        self.query_one("#query", Input).focus()

    async def update_tasks(self):
        if isinstance(self.screen, FilePicker):
            return
        page = self.query_one("#pages", TabbedContent).active
        if page not in self.tables:
            return
        data = await asyncio.to_thread(self.session.call, "tasks", {"history": page == "history"})
        rows = data[page]
        if (page, rows) == self.task_snapshot:
            return
        self.task_snapshot = (page, rows)
        self.tables[page] = rows
        table = self.query_one(f"#{page}-table", DataTable)
        cursor = table.cursor_row
        table.clear()
        for row in rows:
            cells = [str(row["id"]), Text(f"{row['repo']} / {row['path']}"),
                     row["state"], f"{size_text(row['received'])} / {size_text(row['total'])}"]
            if page == "queue":
                eta = row["eta"]
                remaining = f"{eta // 60}m {eta % 60}s" if eta is not None else "—"
                cells.extend([f"{size_text(row['speed'])}/s" if row["speed"] is not None else "—", remaining])
            table.add_row(*cells)
        if rows:
            table.move_cursor(row=min(cursor, len(rows) - 1), animate=False)
        if page == "queue":
            active = sum(row["state"] == "running" for row in rows)
            self.query_one("#queue-status", Static).update(f"{active} downloading · {len(rows)} in queue")

    def on_checkbox_changed(self, event):
        if event.checkbox.id == "proxy-enabled":
            self.query_one("#proxy", Input).disabled = not event.value

    def history_action(self, action):
        rows = self.tables["history"]
        index = self.query_one("#history-table", DataTable).cursor_row
        if not 0 <= index < len(rows):
            return
        path = Path(rows[index]["destination"])
        if action == "copy-path":
            self.copy_to_clipboard(str(path))
            self.notify("Path copied")
        elif not path.parent.is_dir():
            self.notify("Download folder does not exist", severity="error")
        elif os.name == "nt":
            os.startfile(path.parent)
        else:
            command = "open" if sys.platform == "darwin" else "xdg-open"
            subprocess.Popen([command, str(path.parent)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    async def on_button_pressed(self, event):
        action = event.button.id
        if action == "search":
            self.run_worker(self.search(), group="search", exclusive=True)
        elif action == "direct":
            self.open_picker()
        elif action in {"copy-path", "open-folder"}:
            try:
                self.history_action(action)
            except OSError as error:
                self.notify(str(error), severity="error")
        elif action in {"pause", "resume", "retry"}:
            page = "history" if action == "retry" else "queue"
            rows = self.tables[page]
            if not rows:
                return
            index = self.query_one(f"#{page}-table", DataTable).cursor_row
            try:
                await asyncio.to_thread(self.session.call, "resume" if action == "retry" else action,
                                        {"id": rows[index]["id"]})
                await self.update_tasks()
            except (OSError, ValueError, KeyError) as error:
                self.notify(str(error), severity="error")
        elif action in {"auth-set", "auth-remove"}:
            source = self.query_one("#auth-source", Select).value
            field = self.query_one("#auth-token", Input)
            args = {"source": source}
            if action == "auth-set":
                args["token"] = field.value
                field.value = ""
            try:
                status = await asyncio.to_thread(self.session.call, action.replace("-", "_"), args)
                self.notify(f"{SOURCES[source]}: {status}")
            except (OSError, ValueError) as error:
                self.notify(str(error), severity="error")
        elif action == "save":
            values = {key: self.query_one(f"#{key}", Input).value for key in
                      ("destination", "workers", "proxy", "hf_mirror", "civitai_mirror", "ollama_mirror")}
            values["region"] = self.query_one("#region", Select).value
            values["proxy_enabled"] = self.query_one("#proxy-enabled", Checkbox).value
            try:
                await asyncio.to_thread(self.session.call, "configure", {"settings": values})
                self.notify("Settings saved")
            except (OSError, ValueError) as error:
                self.notify(str(error), severity="error")


def main():
    TandemTUI().run()
