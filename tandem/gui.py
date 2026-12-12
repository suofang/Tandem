"""Tandem desktop application."""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import queue
import subprocess
import sys
import tkinter as tk
from tkinter import filedialog, font, messagebox, ttk
import webbrowser

from .service import catalog_for, enqueue, resolve_input, size_text
from .sources import SOURCES
from .store import Store
from .worker import start_worker


BG = "#eff3f8"
SURFACE = "#ffffff"
INK = "#172338"
MUTED = "#576980"
NAV = "#101a2e"
NAV_ACTIVE = "#243555"
ACCENT = "#2457d6"
LINE = "#dce4f0"
SOFT = "#edf3ff"
GOOD = "#147658"
ERROR = "#ad3434"
SOURCE_NAMES = {"": "全部来源"} | SOURCES
SOURCE_KEYS = {value: key for key, value in SOURCE_NAMES.items()}
TYPES = {"不限类型": "", "模型": "model", "数据集": "dataset"}
STATES = {"queued": "排队中", "running": "下载中", "pausing": "正在暂停",
          "paused": "已暂停", "done": "已完成", "failed": "失败"}
PAGES = {"discover": ("发现资源", "搜索模型和数据集，或者直接粘贴仓库地址。"),
         "queue": ("下载队列", "查看实时进度，暂停或恢复文件传输。"),
         "history": ("下载历史", "查找已下载的文件，或重试失败的任务。"),
         "settings": ("设置", "设置下载目录、并发数与网络访问方式。")}


class App:
    def __init__(self, root, store=None):
        self.root = root
        self.store = store or Store()
        self.pool = ThreadPoolExecutor(max_workers=4)
        self.callbacks = queue.SimpleQueue()
        self.results = []
        self.current = ""
        self.search_generation = 0
        self.task_snapshot = None
        self._configure()
        self._layout()
        self.show("discover")
        self.root.after(120, self.poll)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        if self.store.tasks(history=False):
            start_worker(self.store)

    def _configure(self):
        self.root.title("Tandem")
        self.root.geometry("1180x760")
        self.root.minsize(880, 600)
        self.root.configure(bg=BG)
        families = set(font.families(self.root))
        preferences = ("Noto Sans CJK SC", "Microsoft YaHei UI", "PingFang SC", "WenQuanYi Zen Hei")
        self.family = next((name for name in preferences if name in families), "Arial")
        self.root.option_add("*Font", (self.family, 10))
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TFrame", background=SURFACE)
        style.configure("Page.TFrame", background=BG)
        style.configure("TLabel", background=SURFACE, foreground=INK)
        style.configure("TEntry", fieldbackground=SURFACE, foreground=INK, padding=8,
                        bordercolor=LINE, lightcolor=LINE, darkcolor=LINE)
        style.configure("TCombobox", fieldbackground=SURFACE, foreground=INK, padding=7,
                        bordercolor=LINE, lightcolor=LINE, darkcolor=LINE, arrowsize=12)
        style.map("TCombobox", fieldbackground=[("readonly", SURFACE)])
        style.configure("TButton", padding=(12, 8), background=SURFACE, foreground=INK,
                        bordercolor=LINE, lightcolor=LINE, darkcolor=LINE, focuscolor=SURFACE)
        style.map("TButton", background=[("active", SOFT)], foreground=[("disabled", MUTED)])
        style.configure("Primary.TButton", foreground=SURFACE, background=ACCENT, bordercolor=ACCENT,
                        lightcolor=ACCENT, darkcolor=ACCENT, focuscolor=ACCENT,
                        font=(self.family, 10, "bold"))
        style.map("Primary.TButton", background=[("active", "#1b47b7"), ("disabled", "#afbdd7")],
                  foreground=[("disabled", SURFACE)])
        style.configure("Treeview", background=SURFACE, fieldbackground=SURFACE, foreground=INK,
                        borderwidth=0, rowheight=36)
        style.configure("Treeview.Heading", background=SOFT, foreground=MUTED, padding=(7, 9),
                        relief="flat", font=(self.family, 10, "bold"))
        style.map("Treeview", background=[("selected", "#dce8ff")],
                  foreground=[("selected", "#16397f")])
        style.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=SOFT,
                        bordercolor=SOFT, lightcolor=ACCENT, darkcolor=ACCENT)

    def label(self, parent, text="", size=10, color=INK, bg=SURFACE, bold=False, **options):
        return tk.Label(parent, text=text, bg=bg, fg=color, anchor="w",
                        font=(self.family, size, "bold" if bold else "normal"), **options)

    def _layout(self):
        side = tk.Frame(self.root, bg=NAV, width=200)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        brand = tk.Frame(side, bg=NAV)
        brand.pack(fill="x", padx=19, pady=(27, 30))
        mark = tk.Canvas(brand, width=35, height=35, bg=ACCENT, highlightthickness=0)
        mark.create_line(17.5, 7, 17.5, 21, fill=SURFACE, width=2.5)
        mark.create_line(11, 16, 17.5, 22, 24, 16, fill=SURFACE, width=2.5)
        mark.create_line(10, 27, 25, 27, fill=SURFACE, width=2)
        mark.pack(side="left")
        self.label(brand, "Tandem", 19, SURFACE, NAV, True).pack(side="left", padx=9)
        self.nav = {}
        for key, icon in zip(PAGES, ["⌕", "⇣", "◷", "⚙"]):
            button = tk.Button(side, text=f"{icon}   {PAGES[key][0]}", anchor="w", padx=13, pady=11,
                               relief="flat", bd=0, font=(self.family, 12), bg=NAV, fg="#bac9e0",
                               activebackground=NAV_ACTIVE, activeforeground=SURFACE,
                               highlightthickness=0, command=lambda page=key: self.show(page))
            button.pack(fill="x", padx=11, pady=3)
            self.nav[key] = button
        foot = tk.Frame(side, bg=NAV)
        foot.pack(side="bottom", fill="x", padx=22, pady=21)
        self.label(foot, "●", 11, "#63dba7", NAV).pack(side="left", padx=(0, 7))
        self.worker_label = self.label(foot, "本地下载队列", 10, "#bac9e0", NAV)
        self.worker_label.pack(side="left")

        main = tk.Frame(self.root, bg=BG)
        main.pack(side="left", fill="both", expand=True)
        top = tk.Frame(main, bg=BG)
        top.pack(fill="x", padx=27, pady=(22, 15))
        self.title = self.label(top, size=26, bg=BG, bold=True)
        self.title.pack(fill="x")
        self.subtitle = self.label(top, size=11, color=MUTED, bg=BG)
        self.subtitle.pack(fill="x", pady=(4, 0))
        self.content = tk.Frame(main, bg=BG)
        self.content.pack(fill="both", expand=True, padx=27, pady=(0, 18))

    def show(self, page):
        if self.current == page:
            return
        self.search_generation += 1
        self.current = page
        self.title.config(text=PAGES[page][0])
        self.subtitle.config(text=PAGES[page][1])
        self.task_snapshot = None
        for key, button in self.nav.items():
            button.config(bg=NAV_ACTIVE if key == page else NAV, fg=SURFACE if key == page else "#bac9e0")
        for child in self.content.winfo_children():
            child.destroy()
        if page == "discover":
            self.discover()
        elif page == "settings":
            self.settings()
        else:
            self.tasks_page(page == "history")

    def card(self, parent, pad=13, expand=False):
        frame = tk.Frame(parent, bg=SURFACE, highlightbackground=LINE, highlightthickness=1,
                         padx=pad, pady=pad)
        frame.pack(fill="both" if expand else "x", expand=expand, pady=(0, 10))
        return frame

    def combo(self, parent, variable, values, width):
        return ttk.Combobox(parent, textvariable=variable, values=list(values), state="readonly", width=width)

    def tree(self, parent, columns, selectmode="browse"):
        box = ttk.Frame(parent)
        box.pack(fill="both", expand=True)
        widget = ttk.Treeview(box, columns=[item[0] for item in columns], show="headings", selectmode=selectmode)
        scrollbar = ttk.Scrollbar(box, command=widget.yview)
        widget.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        widget.pack(side="left", fill="both", expand=True)
        for key, title, width, stretch in columns:
            widget.heading(key, text=title, anchor="w")
            widget.column(key, width=width, minwidth=52, anchor="w", stretch=stretch)
        widget.tag_configure("odd", background="#f7f9fd")
        return widget

    def discover(self):
        search = self.card(self.content)
        self.label(search, "聚合搜索", 13, bold=True).pack(fill="x", pady=(0, 7))
        row = ttk.Frame(search)
        row.pack(fill="x")
        self.query = tk.StringVar(value=getattr(self, "last_query", ""))
        self.source = tk.StringVar(value=getattr(self, "last_source", "全部来源"))
        self.kind = tk.StringVar(value=getattr(self, "last_kind", "不限类型"))
        entry = ttk.Entry(row, textvariable=self.query)
        entry.pack(side="left", fill="x", expand=True)
        entry.bind("<Return>", lambda _: self.search())
        self.combo(row, self.source, SOURCE_KEYS, 14).pack(side="left", padx=(7, 0))
        self.combo(row, self.kind, TYPES, 9).pack(side="left", padx=7)
        ttk.Button(row, text="搜索", style="Primary.TButton", command=self.search).pack(side="right")

        direct = self.card(self.content)
        self.label(direct, "直接下载", 13, bold=True).pack(fill="x", pady=(0, 7))
        bar = ttk.Frame(direct)
        bar.pack(fill="x")
        direct_var = tk.StringVar()
        reference = ttk.Entry(bar, textvariable=direct_var)
        reference.pack(side="left", fill="x", expand=True)

        def open_direct():
            self.review(direct_var.get(), SOURCE_KEYS[self.source.get()], TYPES[self.kind.get()])

        reference.bind("<Return>", lambda _: open_direct())
        ttk.Button(bar, text="查看文件", command=open_direct).pack(side="right", padx=(7, 0))
        self.label(direct, "支持仓库 ID、来源页面地址和 Ollama 标签，例如 tinyllama:latest",
                   color=MUTED).pack(fill="x", pady=(6, 0))

        result_card = self.card(self.content, expand=True)
        header = ttk.Frame(result_card)
        header.pack(fill="x", pady=(0, 8))
        self.label(header, "搜索结果", 13, bold=True).pack(side="left")
        self.search_info = self.label(header, color=MUTED)
        self.search_info.pack(side="right")
        self.result_table = self.tree(result_card, [("title", "资源名称", 240, True), ("id", "仓库 ID", 205, True),
                                                   ("source", "来源", 112, False), ("type", "类型", 66, False)])
        actions = ttk.Frame(result_card)
        actions.pack(fill="x", side="bottom", before=self.result_table.master, pady=(8, 0))
        ttk.Button(actions, text="打开来源页面", command=self.open_result).pack(side="left")
        ttk.Button(actions, text="查看文件并下载", style="Primary.TButton",
                   command=self.review_selected).pack(side="right")
        self.result_table.bind("<Double-1>", lambda _: self.review_selected())
        self.render_results(getattr(self, "last_status", "输入关键词开始搜索"))

    def background(self, task, done, failed):
        future = self.pool.submit(task)
        self.callbacks.put((future, done, failed))

    def search(self):
        query = self.query.get().strip()
        if not query:
            self.search_info.config(text="请输入关键词", fg=ERROR)
            return
        self.last_query, self.last_source, self.last_kind = query, self.source.get(), self.kind.get()
        source, kind = SOURCE_KEYS[self.last_source], TYPES[self.last_kind]
        self.search_generation += 1
        generation = self.search_generation
        self.search_info.config(text="搜索中…", fg=MUTED)

        def done(value):
            if generation != self.search_generation:
                return
            self.results, errors = value
            summary = f"{len(self.results)} 条结果"
            self.last_status = summary if not errors else summary + "  ·  部分来源访问失败"
            self.render_results(self.last_status)
            if errors:
                details = "\n".join(f"{SOURCES[key]} · {error}" for key, error in errors.items())
                self.search_info.bind("<Button-1>", lambda _: messagebox.showinfo("来源信息", details))

        def failed(error):
            if generation == self.search_generation:
                self.search_info.config(text=str(error), fg=ERROR)

        self.background(lambda: catalog_for(self.store).search(query, source, kind), done, failed)

    def render_results(self, status):
        self.search_info.unbind("<Button-1>")
        self.search_info.config(text=status, fg=MUTED)
        self.result_table.delete(*self.result_table.get_children())
        for index, result in enumerate(self.results):
            self.result_table.insert("", "end", iid=str(index), values=(result.title, result.name,
                                     SOURCES[result.source], "模型" if result.kind == "model" else "数据集"),
                                     tags=("odd",) if index % 2 else ())

    def selected_result(self):
        picked = self.result_table.selection()
        return self.results[int(picked[0])] if picked else None

    def review_selected(self):
        result = self.selected_result()
        if result:
            self.review(result.name, result.source, result.kind)

    def open_result(self):
        result = self.selected_result()
        if result:
            webbrowser.open_new_tab(result.url)

    def review(self, text, source, kind):
        if not text.strip():
            messagebox.showinfo("直接下载", "请输入仓库 ID、资源名称或来源地址。")
            return
        dialog = tk.Toplevel(self.root, bg=BG)
        dialog.title("查看文件 · Tandem")
        dialog.geometry("790x565")
        dialog.minsize(610, 460)
        dialog.transient(self.root)
        section = tk.Frame(dialog, bg=BG)
        section.pack(fill="both", expand=True, padx=19, pady=15)
        self.label(section, text, size=16, bg=BG, bold=True).pack(fill="x", pady=(0, 8))
        options = self.card(section)
        revision, regex = tk.StringVar(), tk.StringVar()
        destination = tk.StringVar(value=self.store.settings()["destination"])
        for index, (caption, variable) in enumerate((("版本 / 标签", revision), ("路径正则", regex),
                                                     ("下载目录", destination))):
            self.label(options, caption).grid(row=index, column=0, padx=(0, 8), pady=3, sticky="w")
            ttk.Entry(options, textvariable=variable).grid(row=index, column=1, pady=3, sticky="ew")
        options.columnconfigure(1, weight=1)
        ttk.Button(options, text="筛选 / 刷新", command=lambda: refresh()).grid(row=1, column=2, padx=(6, 0))
        ttk.Button(options, text="选择", command=lambda: self.browse(destination, dialog)).grid(
            row=2, column=2, padx=(6, 0), sticky="ew")
        container = self.card(section, expand=True)
        files = self.tree(container, [("path", "相对路径", 435, True), ("size", "大小", 105, False)], "extended")
        actions = ttk.Frame(section, style="Page.TFrame")
        actions.pack(fill="x", side="bottom", before=container)
        info = self.label(actions, "正在读取文件列表…", bg=BG, color=MUTED)
        info.pack(side="left")
        ttk.Button(actions, text="全选", command=lambda: files.selection_set(files.get_children())).pack(
            side="right", padx=5)
        pending = [None, []]
        generation = 0

        def queue_selection():
            selected = sorted(map(int, files.selection()))
            if not selected:
                info.config(text="请选择至少一个文件", fg=ERROR)
                return
            ref, assets = pending
            try:
                ids = enqueue(self.store, ref, [assets[index] for index in selected], destination.get())
            except (ValueError, OSError) as error:
                info.config(text=str(error), fg=ERROR)
                return
            dialog.destroy()
            self.show("queue")
            self.task_details.config(text=f"已排队 {len(ids)} 个文件")

        add = ttk.Button(actions, text="下载所选", style="Primary.TButton", command=queue_selection,
                         state="disabled")
        add.pack(side="right")

        def refresh():
            nonlocal generation
            generation += 1
            ticket = generation
            args = (text, source, kind, revision.get(), regex.get())
            info.config(text="正在读取文件列表…", fg=MUTED)
            add.config(state="disabled")

            def done(value):
                if not dialog.winfo_exists() or ticket != generation:
                    return
                pending[:] = value
                ref, assets = value
                files.delete(*files.get_children())
                for index, asset in enumerate(assets):
                    files.insert("", "end", str(index), values=(asset.path, size_text(asset.size)),
                                 tags=("odd",) if index % 2 else ())
                files.selection_set(files.get_children())
                info.config(text=f"{SOURCES[ref.source]} · {len(assets)} 个文件", fg=MUTED)
                add.config(state="normal")

            def failed(error):
                if dialog.winfo_exists() and ticket == generation:
                    info.config(text=str(error), fg=ERROR)

            self.background(lambda: resolve_input(catalog_for(self.store), *args), done, failed)

        refresh()

    def tasks_page(self, history):
        summary = self.card(self.content)
        self.counter = self.label(summary, size=13, bold=True)
        self.counter.pack(fill="x")
        self.progress_bar = ttk.Progressbar(summary, maximum=100)
        if not history:
            self.progress_bar.pack(fill="x", pady=(8, 0))
        card = self.card(self.content, expand=True)
        self.task_tree = self.tree(card, [("id", "编号", 58, False), ("resource", "资源 / 文件", 310, True),
                                         ("state", "状态", 80, False), ("progress", "进度", 145, False)])
        self.task_tree.bind("<<TreeviewSelect>>", lambda _: self.show_task_details())
        row = ttk.Frame(card)
        row.pack(fill="x", side="bottom", before=self.task_tree.master, pady=(8, 0))
        ttk.Button(row, text="打开目录", command=self.open_task_directory).pack(side="left")
        if not history:
            ttk.Button(row, text="暂停", command=lambda: self.task_action("pause")).pack(side="right", padx=(5, 0))
        ttk.Button(row, text="重试" if history else "恢复", style="Primary.TButton",
                   command=lambda: self.task_action("resume")).pack(side="right")
        self.task_details = self.label(card, color=MUTED, wraplength=650, justify="left")
        self.task_details.pack(fill="x", side="bottom", before=self.task_tree.master, pady=(7, 0))
        self.refresh_tasks(history)

    def refresh_tasks(self, history):
        tasks = self.store.tasks(history=history)
        snapshot = [(t["id"], t["state"], t["received"], t["total"], t["error"]) for t in tasks]
        if snapshot == self.task_snapshot:
            return
        self.task_snapshot = snapshot
        picked = self.task_tree.selection()
        saved_scroll = self.task_tree.yview()[0]
        self.task_tree.delete(*self.task_tree.get_children())
        self.task_rows = {str(t["id"]): t for t in tasks}
        for index, (key, task) in enumerate(self.task_rows.items()):
            state = STATES[task["state"]]
            progress = f"{size_text(task['received'])} / {size_text(task['total'])}"
            self.task_tree.insert("", "end", key, values=(key, f"{task['repo']}  ·  {task['path']}", state,
                                                          progress), tags=("odd",) if index % 2 else ())
        if picked and picked[0] in self.task_rows:
            self.task_tree.selection_set(picked[0])
        self.task_tree.yview_moveto(saved_scroll)
        if history:
            self.counter.config(text=f"{sum(row['state'] == 'done' for row in tasks)} 个已完成  ·  "
                                f"{sum(row['state'] == 'failed' for row in tasks)} 个失败")
        else:
            running = sum(row["state"] == "running" for row in tasks)
            self.counter.config(text=f"{running} 个正在下载  ·  {len(tasks)} 个排队或进行中的文件")
            known = [row for row in tasks if row["total"]]
            total = sum(row["total"] for row in known)
            self.progress_bar.config(value=100 * sum(row["received"] for row in known) / total if total else 0)
            self.worker_label.config(text=f"{running} 个正在下载" if running else "本地下载队列")

    def selected_task(self):
        selection = self.task_tree.selection()
        return self.task_rows.get(selection[0]) if selection else None

    def show_task_details(self):
        row = self.selected_task()
        if row:
            self.task_details.config(text=row["error"] or row["destination"], fg=ERROR if row["error"] else MUTED)

    def task_action(self, action):
        row = self.selected_task()
        if not row:
            self.task_details.config(text="请先选择任务", fg=ERROR)
            return
        try:
            getattr(self.store, action)(row["id"])
            if action == "resume":
                start_worker(self.store)
                self.show("queue")
        except (ValueError, OSError) as error:
            self.task_details.config(text=str(error), fg=ERROR)

    def open_task_directory(self):
        row = self.selected_task()
        if row:
            folder = Path(row["destination"]).parent
            if folder.is_dir():
                try:
                    if os.name == "nt":
                        os.startfile(folder)
                    else:
                        opener = "open" if sys.platform == "darwin" else "xdg-open"
                        subprocess.Popen([opener, str(folder)])
                except OSError as error:
                    self.task_details.config(text=str(error), fg=ERROR)
            else:
                self.task_details.config(text="目录尚未创建", fg=MUTED)

    def browse(self, variable, parent):
        chosen = filedialog.askdirectory(parent=parent, initialdir=variable.get() or str(Path.home()))
        if chosen:
            variable.set(chosen)

    def settings(self):
        values = self.store.settings()
        variables = {key: tk.StringVar(value=value) for key, value in values.items()}
        basic = self.card(self.content)
        self.label(basic, "下载", 14, bold=True).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))
        self.field(basic, "保存目录", variables["destination"], 1)
        ttk.Button(basic, text="选择目录", command=lambda: self.browse(variables["destination"], self.root)).grid(
            row=1, column=2, padx=(6, 0))
        self.field(basic, "并行文件数", variables["workers"], 2)
        network = self.card(self.content)
        self.label(network, "网络与镜像", 14, bold=True).grid(row=0, column=0, columnspan=3,
                                                           sticky="w", pady=(0, 6))
        self.field(network, "地区策略", variables["region"], 1, ("auto", "cn", "global"))
        self.field(network, "HTTP(S) 代理", variables["proxy"], 2, obscured=True)
        for index, name in enumerate(("hf", "civitai", "ollama"), 3):
            self.field(network, f"{SOURCES[name]} 镜像", variables[f"{name}_mirror"], index)
        self.label(network, "自动模式根据本机地区和时区选择路线。镜像需提供兼容接口，令牌使用环境变量。",
                   color=MUTED, wraplength=650, justify="left").grid(
                       row=6, column=0, columnspan=3, sticky="w", pady=(7, 0))
        save_bar = tk.Frame(self.content, bg=BG)
        save_bar.pack(fill="x", pady=(3, 0))
        info = self.label(save_bar, bg=BG)
        info.pack(side="left")

        def save():
            try:
                self.store.configure({key: variable.get().strip() for key, variable in variables.items()})
                info.config(text="设置已保存", fg=GOOD)
            except (OSError, ValueError) as error:
                info.config(text=str(error), fg=ERROR)

        ttk.Button(save_bar, text="保存设置", style="Primary.TButton", command=save).pack(side="right")

    def field(self, frame, text, variable, row, choices=None, obscured=False):
        self.label(frame, text, width=21).grid(row=row, column=0, sticky="w", pady=4)
        widget = (self.combo(frame, variable, choices, 15) if choices else
                  ttk.Entry(frame, textvariable=variable, show="•" if obscured else ""))
        widget.grid(row=row, column=1, sticky="ew", pady=4)
        frame.columnconfigure(1, weight=1)

    def poll(self):
        deferred = []
        while not self.callbacks.empty():
            future, done, failed = self.callbacks.get()
            if not future.done():
                deferred.append((future, done, failed))
                continue
            error = future.exception()
            if error:
                failed(error)
            else:
                done(future.result())
        for item in deferred:
            self.callbacks.put(item)
        if self.current in {"queue", "history"}:
            self.refresh_tasks(self.current == "history")
        self.root.after(300, self.poll)

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
