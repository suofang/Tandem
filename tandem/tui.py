"""Interactive terminal client for Tandem."""

import asyncio
from dataclasses import replace
from functools import partial
import os
from pathlib import Path
import subprocess
import sys
import webbrowser

from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.css.query import NoMatches
from textual.screen import ModalScreen
from textual.theme import Theme
from textual.widgets import (Button, Checkbox, DataTable, Footer, Header, Input, Label, Select,
                             Static, TabbedContent, TabPane, Tree)

from .credentials import TOKEN_VARIABLES
from .desktop_api import DesktopSession
from .i18n import LANGUAGES, translate
from .service import size_text
from .sources import CAPABILITIES, SOURCES
from .store import Store
from .worker import start_worker

def source_options(t):
    return [(t("all_sources"), ""), *[(name, key) for key, name in SOURCES.items()]]


def kind_options(t):
    return [(t("all_resources"), ""), (t("model"), "model"), (t("dataset"), "dataset")]


class FilePicker(ModalScreen):
    BINDINGS = [("escape", "dismiss", "")]
    CSS = """
    FilePicker { align: center middle; background: $background 75%; }
    #picker { width: 90%; height: 90%; padding: 1 2; border: round $accent; background: $surface; }
    #picker-title { text-style: bold; margin-bottom: 1; }
    #picker-source > Select, #picker-filters > Input { width: 1fr; }
    #picker-files { height: 1fr; margin: 1 0; }
    #picker-actions { height: 3; align: right middle; }
    #picker-status { width: 1fr; padding: 1 0; }
    """

    def __init__(self, session, t, result=None):
        super().__init__()
        self.session = session
        self.t = t
        self.result = result or {}
        self.preview = None
        self.selected = set()
        self.file_nodes = []

    def compose(self) -> ComposeResult:
        with Vertical(id="picker"):
            yield Label(Text(self.result.get("name", self.t("direct"))), id="picker-title")
            yield Input(self.result.get("name", ""), placeholder=self.t("reference_hint"), id="reference")
            with Horizontal(id="picker-source"):
                yield Select(source_options(self.t), value=self.result.get("source", ""), allow_blank=False, id="picker-provider")
                yield Select(kind_options(self.t), value=self.result.get("kind", ""), allow_blank=False, id="picker-kind")
            with Horizontal(id="picker-filters"):
                yield Input(placeholder=self.t("revision"), id="picker-revision")
                yield Input(placeholder=self.t("picker_wildcard"), id="picker-pattern")
                yield Button(self.t("read_files"), id="read-files")
            yield Label(self.t("picker_examples"))
            yield Tree(self.t("files"), id="picker-files")
            yield Input(self.session.store.settings()["destination"], placeholder=self.t("save_to"), id="picker-destination")
            yield Checkbox(self.t("flat"), id="picker-flat")
            with Horizontal(id="picker-actions"):
                yield Static("", id="picker-status", markup=False)
                yield Button(self.t("queue_files"), variant="primary", id="queue-files", disabled=True)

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
        status.update(self.t("reading_files"))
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
        self.query_one("#picker-status", Static).update(self.t("selected_count", count=len(self.selected)))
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


class TaskMenu(ModalScreen):
    BINDINGS = [("escape", "dismiss", "")]
    def __init__(self, actions, t):
        super().__init__()
        self.actions = actions
        self.t = t

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="task-menu"):
            yield Label(self.t("download_actions"))
            for action, label in self.actions:
                yield Button(self.t(label), name=action)
            yield Button(self.t("cancel"), name="cancel")

    def on_button_pressed(self, event):
        self.dismiss(None if event.button.name == "cancel" else event.button.name)


class DeleteTask(ModalScreen):
    AUTO_FOCUS = "#delete-cancel"
    BINDINGS = [("escape", "dismiss", "")]

    def __init__(self, t):
        super().__init__()
        self.t = t

    def compose(self) -> ComposeResult:
        with Vertical(id="delete-confirm"):
            yield Label(self.t("confirm_delete_selected", count=1))
            yield Checkbox(self.t("delete_files"), id="delete-files")
            with Horizontal(classes="task-buttons"):
                yield Button(self.t("cancel"), id="delete-cancel")
                yield Button(self.t("confirm_delete"), id="delete-submit", variant="error")

    def on_button_pressed(self, event):
        if event.button.id == "delete-submit":
            self.dismiss(self.query_one("#delete-files", Checkbox).value)
        else:
            self.dismiss(None)


class TandemTUI(App):
    TITLE = "Tandem"
    BINDINGS = [("ctrl+q", "quit", "quit"), ("ctrl+n", "direct", "direct"),
                ("ctrl+f", "focus_search", "search")]
    CSS = """
    TaskMenu, DeleteTask { align: center middle; background: $background 75%; }
    #task-menu, #delete-confirm { width: 48; max-width: 95%; height: auto; max-height: 95%;
                                 padding: 1 2; border: round $accent; background: $surface; }
    #task-menu Button { width: 1fr; }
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
        self.search_outcome = None
        self.initial_page = "discover"
        self.language = self.session.store.settings()["language"]
        self.t = partial(translate, self.language)
        self.translate_bindings()
        self.tables = {"queue": [], "history": []}
        self.task_snapshot = None
        self.register_theme(Theme(
            name="tandem", primary="#92c29f", background="#18231d",
            surface="#26382d", panel="#34483b", dark=True,
        ))
        self.theme = "tandem"

    def translate_bindings(self):
        # Keep Textual's inherited bindings and translate only Tandem's shortcuts.
        for key, action, label in type(self).BINDINGS:
            bindings = self._bindings.key_to_bindings[key]
            self._bindings.key_to_bindings[key] = [
                replace(binding, description=self.t(label)) if binding.action == action else binding
                for binding in bindings
            ]
        self.refresh_bindings()

    def compose(self) -> ComposeResult:
        yield Header()
        with TabbedContent(initial=self.initial_page, id="pages"):
            with TabPane(self.t("discover"), id="discover"):
                with Horizontal(id="search-bar"):
                    yield Input(placeholder=self.t("search_query"), id="query")
                    yield Select(source_options(self.t), value="", allow_blank=False, id="provider")
                with Horizontal():
                    yield Select(kind_options(self.t), value="", allow_blank=False, id="kind")
                    yield Button(self.t("search"), variant="primary", id="search")
                    yield Button(self.t("direct"), id="direct")
                yield Static(self.t("search_hint"), classes="status",
                             id="search-status", markup=False)
                yield DataTable(id="results", cursor_type="row")
            with TabPane(self.t("tui_queue"), id="queue"):
                yield Static("", classes="status", id="queue-status", markup=False)
                yield DataTable(id="queue-table", cursor_type="row")
                with Horizontal(classes="task-buttons"):
                    yield Button(self.t("pause_selected"), id="pause")
                    yield Button(self.t("resume_selected"), id="resume", variant="primary")
                    yield Button(self.t("download_actions"), id="queue-actions")
            with TabPane(self.t("tui_history"), id="history"):
                yield DataTable(id="history-table", cursor_type="row")
                with Horizontal(classes="task-buttons"):
                    yield Button(self.t("download_actions"), id="history-actions")
            with TabPane(self.t("settings"), id="settings"):
                with VerticalScroll(id="settings-fields"):
                    options = self.session.store.settings()
                    yield Label(self.t("language"))
                    yield Select([(label, code) for code, label in LANGUAGES.items()],
                                 value=self.language, allow_blank=False, id="language")
                    yield Label(self.t("language_example"))
                    yield Label(self.t("settings_destination"))
                    yield Input(str(options["destination"]), placeholder="~/Downloads/Tandem", id="destination")
                    yield Label(self.t("example_setting", name=self.t("settings_workers"), example="4 (1–16)"))
                    yield Input(str(options["workers"]), type="integer", id="workers")
                    yield Label(self.t("example_setting", name=self.t("region"), example=self.t("region_cn")))
                    yield Select([(self.t("region_" + key), key) for key in ("auto", "cn", "global")],
                                 value=options["region"], allow_blank=False, id="region")
                    yield Checkbox(self.t("proxy_toggle"), value=options["proxy_enabled"], id="proxy-enabled")
                    examples = {"proxy": "http://127.0.0.1:7890", "hf_mirror": "https://hf-mirror.com, https://hf-mirror.example",
                                "civitai_mirror": "https://civitai-mirror.example, https://civitai-backup.example",
                                "ollama_mirror": "https://ollama-mirror.example, https://ollama-backup.example"}
                    for field, example in examples.items():
                        yield Label(self.t("example_setting", name=self.t(field), example=example))
                        yield Input(options[field], id=field,
                                    disabled=field == "proxy" and not options["proxy_enabled"])
                    yield Button(self.t("settings_save"), id="save", variant="primary")
                    yield Label(self.t("auth_heading"))
                    yield Select([(SOURCES[key], key) for key in TOKEN_VARIABLES],
                                 value="hf", allow_blank=False, id="auth-source")
                    yield Input(placeholder=self.t("auth_token_example"), id="auth-token", password=True)
                    with Horizontal(classes="task-buttons"):
                        yield Button(self.t("auth_save"), id="auth-set")
                        yield Button(self.t("auth_remove_full"), id="auth-remove")
        yield Footer()

    def setup_tables(self):
        self.query_one("#results", DataTable).add_columns(self.t("resource_name"), self.t("repository"), self.t("source"), self.t("kind"))
        for page in self.tables:
            table = self.query_one(f"#{page}-table", DataTable)
            table.add_columns("ID", self.t("file_name"), self.t("status"), self.t("progress"))
            if page == "queue":
                table.add_columns(self.t("speed"), self.t("remaining"))
        self.render_search()

    def on_mount(self):
        self.setup_tables()
        if any(row["state"] in {"queued", "running", "pausing", "deleting"} for row in self.session.store.tasks(history=False)):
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
        status.update(self.t("searching"))
        try:
            provider = self.query_one("#provider", Select).value
            kind = self.query_one("#kind", Select)
            if provider and kind.value and kind.value not in CAPABILITIES[provider]:
                kind.value = ""
            result = await asyncio.to_thread(self.session.call, "search", {
                "query": query, "source": provider, "kind": kind.value
            })
            self.results = result["results"]
            self.search_outcome = result
            self.render_search()
            if self.results:
                self.query_one("#results", DataTable).focus()
        except (OSError, ValueError, KeyError) as error:
            self.search_outcome = str(error)
            status.update(str(error))

    def render_search(self):
        table = self.query_one("#results", DataTable)
        table.clear()
        for row in self.results:
            table.add_row(Text(row["title"]), Text(row["name"]), SOURCES[row["source"]],
                          self.t(row["kind"] + "_single"))
        if self.search_outcome is None:
            return
        if isinstance(self.search_outcome, str):
            message = self.search_outcome
        else:
            errors = ", ".join(SOURCES[key] for key in self.search_outcome["errors"])
            message = self.t("result_count", count=len(self.results))
            if errors:
                message += " · " + self.t("results_unavailable", sources=errors)
        self.query_one("#search-status", Static).update(message)

    async def apply_language(self, language):
        if language == self.language:
            return
        self.workers.cancel_group(self, "search")
        self.initial_page = "settings"
        query = self.query_one("#query", Input).value
        selections = {key: self.query_one(f"#{key}", Select).value for key in ("provider", "kind")}
        self.language = language
        self.t = partial(translate, language)
        self.translate_bindings()
        await self.recompose()
        self.call_after_refresh(self.restore_language_view, query, selections)

    def restore_language_view(self, query, selections):
        self.task_snapshot = None
        self.setup_tables()
        self.query_one("#query", Input).value = query
        for key, value in selections.items():
            self.query_one(f"#{key}", Select).value = value
        self.query_one("#pages", TabbedContent).active = self.initial_page
        self.query_one("#language", Select).focus()
        self.notify(self.t("settings_saved"))

    def on_input_submitted(self, event):
        if event.input.id == "query":
            self.run_worker(self.search(), group="search", exclusive=True)

    def on_data_table_row_selected(self, event):
        if event.data_table.id == "results" and self.results:
            self.open_picker(self.results[event.cursor_row])
        elif event.data_table.id in {"queue-table", "history-table"}:
            self.open_task_menu(event.data_table.id.removesuffix("-table"))

    def open_picker(self, resource=None):
        def queued(ids):
            if ids:
                self.query_one("#pages", TabbedContent).active = "queue"
                self.notify(self.t("queued_files", count=len(ids)))
        self.push_screen(FilePicker(self.session, self.t, resource), queued)

    def action_direct(self):
        self.open_picker()

    def action_focus_search(self):
        self.query_one("#pages", TabbedContent).active = "discover"
        self.query_one("#query", Input).focus()

    async def update_tasks(self):
        screen = self.screen
        if isinstance(screen, ModalScreen):
            return
        try:
            pages = screen.query_one("#pages", TabbedContent)
            page = pages.active
            if page not in self.tables:
                return
            table = pages.query_one(f"#{page}-table", DataTable)
            status = pages.query_one("#queue-status", Static) if page == "queue" else None
        except NoMatches:
            # A refresh can start as Textual removes the screen's widgets.
            return
        data = await asyncio.to_thread(self.session.call, "tasks", {"history": page == "history"})
        if self.screen is not screen or not table.is_attached or pages.active != page:
            return
        rows = data[page]
        if (page, rows) == self.task_snapshot:
            return
        self.task_snapshot = (page, rows)
        cursor = table.cursor_row
        previous_rows = self.tables[page]
        if 0 <= cursor < len(previous_rows):
            selected_id = previous_rows[cursor]["id"]
            cursor = next((index for index, row in enumerate(rows) if row["id"] == selected_id), cursor)
        self.tables[page] = rows
        table.clear()
        for row in rows:
            cells = [str(row["id"]), Text(f"{row['repo']} / {row['path']}"),
                     self.t("state_" + row["state"]), f"{size_text(row['received'])} / {size_text(row['total'])}"]
            if page == "queue":
                eta = row["eta"]
                remaining = self.t("minutes_seconds", minutes=eta // 60, seconds=eta % 60) if eta is not None else "—"
                cells.extend([f"{size_text(row['speed'])}/s" if row["speed"] is not None else "—", remaining])
            table.add_row(*cells)
        if rows:
            table.move_cursor(row=min(cursor, len(rows) - 1), animate=False)
        if status is not None:
            active = sum(row["state"] == "running" for row in rows)
            status.update(self.t("running_count", count=active) + " · " + self.t("queue_count", count=len(rows)))

    def on_checkbox_changed(self, event):
        if event.checkbox.id == "proxy-enabled":
            self.query_one("#proxy", Input).disabled = not event.value

    def open_task_menu(self, page):
        index = self.query_one(f"#{page}-table", DataTable).cursor_row
        if not 0 <= index < len(self.tables[page]):
            return
        row = self.tables[page][index]
        actions = [("folder", "open_folder"), ("copy", "copy_url"), ("source", "open_website")]
        if row["state"] != "deleting":
            actions.append(("delete", "delete_tasks"))
        if row["state"] == "failed":
            actions.insert(0, ("restart", "restart_download"))
        self.push_screen(TaskMenu(actions, self.t), lambda action: self.choose_task_action(action, row["id"]))

    def choose_task_action(self, action, task_id):
        if action == "delete":
            def confirmed(delete_files):
                if delete_files is not None:
                    self.run_worker(self.task_action(action, task_id, delete_files))
            self.push_screen(DeleteTask(self.t), confirmed)
        elif action:
            self.run_worker(self.task_action(action, task_id))

    async def task_action(self, action, task_id, delete_files=False):
        try:
            if action in {"copy", "folder", "source"}:
                field = {"copy": "url", "folder": "destination", "source": "source_page"}[action]
                values = await asyncio.to_thread(self.session.call, "task_targets", {"ids": [task_id], "field": field})
                if not values:
                    self.notify(self.t("invalid_record"), severity="error")
                elif action == "copy":
                    self.copy_to_clipboard(values[0])
                    self.notify(self.t("url_copied", count=1))
                elif action == "source":
                    if not await asyncio.to_thread(webbrowser.open, values[0]):
                        self.notify(self.t("source_open_failed"), severity="error")
                else:
                    folder = Path(values[0]).parent
                    folder.mkdir(parents=True, exist_ok=True)
                    if os.name == "nt":
                        os.startfile(folder)
                    else:
                        command = "open" if sys.platform == "darwin" else "xdg-open"
                        subprocess.Popen([command, str(folder)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
            result = await asyncio.to_thread(self.session.call, "task_batch",
                                             {"action": action, "ids": [task_id], "delete_files": delete_files})
            for error in result["errors"]:
                self.notify(error["message"], severity="error")
            await self.update_tasks()
        except (OSError, ValueError, KeyError) as error:
            self.notify(str(error), severity="error")

    async def on_button_pressed(self, event):
        action = event.button.id
        if action == "search":
            self.run_worker(self.search(), group="search", exclusive=True)
        elif action == "direct":
            self.open_picker()
        elif action in {"queue-actions", "history-actions"}:
            self.open_task_menu(action.removesuffix("-actions"))
        elif action in {"pause", "resume"}:
            index = self.query_one("#queue-table", DataTable).cursor_row
            if 0 <= index < len(self.tables["queue"]):
                await self.task_action(action, self.tables["queue"][index]["id"])
        elif action in {"auth-set", "auth-remove"}:
            source = self.query_one("#auth-source", Select).value
            field = self.query_one("#auth-token", Input)
            args = {"source": source}
            if action == "auth-set":
                args["token"] = field.value
                field.value = ""
            try:
                status = await asyncio.to_thread(self.session.call, action.replace("-", "_"), args)
                self.notify(SOURCES[source] + " · " + self.t("auth_" + status))
            except (OSError, ValueError) as error:
                self.notify(str(error), severity="error")
        elif action == "save":
            values = {key: self.query_one(f"#{key}", Input).value for key in
                      ("destination", "workers", "proxy", "hf_mirror", "civitai_mirror", "ollama_mirror")}
            values["region"] = self.query_one("#region", Select).value
            values["language"] = self.query_one("#language", Select).value
            values["proxy_enabled"] = self.query_one("#proxy-enabled", Checkbox).value
            try:
                saved = await asyncio.to_thread(self.session.call, "configure", {"settings": values})
                if saved["language"] == self.language:
                    self.notify(self.t("settings_saved"))
                else:
                    await self.apply_language(saved["language"])
            except (OSError, ValueError) as error:
                self.notify(str(error), severity="error")


def main():
    TandemTUI().run()
