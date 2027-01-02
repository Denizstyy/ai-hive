#!/usr/bin/env python3
"""AI HIVE native Linux desktop client (Tkinter, standard library only)."""
import contextlib
import fcntl
import json
import logging
import logging.handlers
import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

ROOT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT_DIR))
from hive import extension, lifecycle  # noqa: E402
from hive.look import (BG, BLUE, FIELD, GREEN, GREY, HONEY, HONEY_LIGHT, INK, LINE, MUTED, ORANGE, PANEL,  # noqa: E402
                       RAISED, RED, SELECT, TEXT, Images, mix)
from hive.paths import (BASE_URL, HOST, PORT, VERSION, bridge_log, cache_dir, extension_dir,  # noqa: E402
                        install_dir, runtime_dir, state_dir, version_key, write_private)
from hive.project import ROLES, workers  # noqa: E402
from hive.sites import SITES  # noqa: E402

log = logging.getLogger("ai-hive.app")

STATES = {
    "queued": ("Sırada", ORANGE), "delivering": ("İletiliyor", ORANGE),
    "submitted": ("Gönderildi, yanıt bekleniyor", BLUE), "answering": ("Yanıtlıyor", BLUE),
    "answered": ("Yanıtladı", GREEN), "failed": ("Başarısız", RED), "cancelled": ("İptal edildi", GREY),
}
PROJECT_STATES = {"running": ("Çalışıyor", BLUE), "paused": ("Duraklatıldı", ORANGE),
                  "done": ("Tamamlandı", GREEN), "stopped": ("Bitirildi", GREY)}
MODES = {"broadcast": "Tüm bağlı AI'lara", "selected": "Yalnızca seçili AI'lara",
         "round_robin": "Sırayla birine", "manual": "İletme"}
ADDON_PAGE = "about:debugging#/runtime/this-firefox"
POLL_MS = 1200

_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class ApiError(RuntimeError):
    pass


def api(path, data=None, timeout=5):
    """Call the local bridge; loopback traffic never goes through a proxy."""
    raw = None if data is None else json.dumps(data).encode()
    request = urllib.request.Request(BASE_URL + path, data=raw, headers={"Content-Type": "application/json"})
    try:
        with _opener.open(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        try:
            reason = json.load(error).get("error", "")
        except ValueError:
            reason = ""
        raise ApiError(reason or f"HTTP {error.code}") from error


def agent_status(agent):
    """(text, colour) for a session, taken only from what the bridge reports."""
    status = agent["status"]
    if status == "connected":
        if agent["activity"] == "generating":
            return "Yanıtlıyor", BLUE
        return (agent["detail"], ORANGE) if agent["detail"] else ("Bağlı ve hazır", GREEN)
    if status == "not_ready":
        return agent["detail"] or "Sayfa mesaj kabul etmiyor", ORANGE
    if status == "waiting":
        return "Sekmeden yanıt gelmiyor", ORANGE
    return "Bağlantı koptu", GREY


def turn_title(turn):
    text = " ".join((turn["text"] or "Web sohbeti").split())
    if turn["kind"] == "evaluation":
        text = "Ortak değerlendirme"
    stamp = datetime.fromtimestamp(turn["time"]).strftime("%d.%m %H:%M")
    return f"{stamp}  {text[:70]}{'…' if len(text) > 70 else ''}"


def export_markdown(history):
    lines = ["# AI HIVE sohbet geçmişi", ""]
    for item in history:
        stamp = datetime.fromtimestamp(item.get("time", 0)).strftime("%Y-%m-%d %H:%M:%S")
        speaker = "Sen" if item.get("role") == "user" else item.get("site", "AI")
        lines += [f"## {speaker} · {stamp}", "", item.get("text", ""), ""]
    return "\n".join(lines)


def project_markdown(project):
    lines = ["# AI HIVE projesi", "", project["goal"], ""]
    for item in project["steps"]:
        lines += [f"## {item['title']} · {item['label']}", "", item["text"], ""]
    return "\n".join(lines)


class HiveApp:
    def __init__(self, root, manage_bridge=True):
        self.root = root
        self.manage_bridge = manage_bridge
        self.results = queue.Queue()
        self.closing = False
        self.restart_after_close = False
        self.started_bridge = False
        self.bridge_state = ("Bridge başlatılıyor…", ORANGE)
        self.bridge_busy = False
        self.failures = 0
        self.next_recovery = 0
        self.status = None
        self.pid = None
        self.agents, self.turns, self.history, self.events = [], [], [], []
        self.project = None
        self.project_shown = self.project_state = None
        self.rev = None
        self.raise_seq = None
        self.deselected = set()
        self.agent_signature = self.feed_signature = self.compare_signature = None
        self.compare_choice = None
        self.copy_targets = {}
        self.banner_key = None
        self.settings_window = self.addon_window = None
        self.update_available = None
        self.ui = self._load_ui()
        self.deselected = {str(site) for site in self.ui.get("deselected", [])}

        root.title("AI HIVE")
        root.configure(bg=BG)
        self.scale = max(1.0, root.winfo_fpixels("1i") / 96)
        width = min(self.px(1280), root.winfo_screenwidth() - 40)
        height = min(self.px(820), root.winfo_screenheight() - 80)
        root.geometry(f"{width}x{height}")
        root.minsize(min(self.px(980), width), min(self.px(620), height))
        self.images, self.styles = Images(root, self.px), set()
        self._style()
        self._icon()
        self._build()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Control-q>", lambda _event: self.close())
        self._pump()
        if manage_bridge:
            self.start_bridge()
            self.background(extension.sync, self._extension_synced, self._extension_failed)
            root.after(4000, self.check_updates)
        self._poll()

    # -- infrastructure --------------------------------------------------
    def px(self, value):
        return int(value * self.scale)

    def _load_ui(self):
        try:
            value = json.loads((state_dir() / "ui.json").read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_ui(self):
        self.ui["deselected"] = sorted(self.deselected)
        try:
            write_private(state_dir() / "ui.json", json.dumps(self.ui))
        except OSError as error:
            log.warning("ui.json could not be saved: %s", error.strerror)

    def background(self, work, done=None, failed=None):
        """Run `work` off the UI thread; callbacks run on the UI thread."""
        def worker():
            try:
                value = work()
            except Exception as error:
                log.warning("%s: %s", getattr(work, "__name__", "task"), error)
                self.results.put((failed or self._show_failure, error))
            else:
                if done:
                    self.results.put((done, value))
        threading.Thread(target=worker, daemon=True).start()

    def _pump(self):
        while True:
            try:
                callback, value = self.results.get_nowait()
            except queue.Empty:
                break
            if self.closing:
                return
            callback(value)
        if not self.closing:
            self.root.after(60, self._pump)

    def _show_failure(self, error):
        if isinstance(error, (ApiError, lifecycle.BridgeError)):
            self.notify(str(error), RED)
        else:
            self.notify("Bridge'e ulaşılamadı. İşlem yapılmadı.", RED)

    # -- bridge ----------------------------------------------------------
    def start_bridge(self, action=lifecycle.ensure):
        if self.bridge_busy:
            return
        self.bridge_busy = True
        self._set_bridge("Bridge başlatılıyor…", ORANGE)

        def work():
            # Noted at once: the window may be closed before `done` runs, and must stop the bridge then too.
            if action():
                self.started_bridge = True

        def done(_result):
            self.bridge_busy = False
            self.failures = 0

        def failed(error):
            self.bridge_busy = False
            self.next_recovery = time.monotonic() + 20
            self._set_bridge("Bridge çalışmıyor", RED)
            self.notify(str(error), RED, [("Yeniden dene", self.start_bridge)], key="bridge")
        self.background(work, done, failed)

    def _set_bridge(self, text, colour):
        self.bridge_state = (text, colour)
        self.bridge_pill.config(text="●  " + text, fg=colour)

    def _poll(self):
        if self.closing:
            return
        rev = self.rev

        def fetch():
            return api("/api/status" + (f"?since={rev}" if rev is not None else ""), timeout=3)
        self.background(fetch, self._received, self._unreachable)

    def _received(self, data):
        self.failures = 0
        self.status = data
        if "history" in data:
            self.history, self.turns, self.events = data["history"], data["turns"], data["events"]
            self.project = data.get("project")
        self.rev, self.pid, self.agents = data["rev"], data["pid"], data["agents"]
        self._set_bridge("Bridge çalışıyor", GREEN)
        if version_key(data["version"]) > version_key(VERSION) and self.banner_key != "restart":
            # Installed from a terminal while this older window stayed open.
            self.notify(f"AI HIVE {data['version']} kuruldu, ama bu pencere hâlâ {VERSION}.", ORANGE,
                        [("Yeniden başlat", self.restart)], key="restart")
        if self.banner_key == "bridge":
            self.hide_banner()
        if self.raise_seq is not None and data["raise_seq"] > self.raise_seq:
            self.show_window()
        self.raise_seq = data["raise_seq"]
        self._render()
        self._offer_pairing(data["pairing"])
        self.root.after(POLL_MS, self._poll)

    def _unreachable(self, _error):
        self.failures += 1
        if not self.bridge_busy and self.failures >= 2:
            # Nothing may look connected while the bridge is down.
            self.agents, self.status = [], None
            self._set_bridge("Bridge çalışmıyor", RED)
            self._render()
            if self.manage_bridge and time.monotonic() > self.next_recovery:
                self.next_recovery = time.monotonic() + 20
                self.start_bridge()
        self.root.after(POLL_MS, self._poll)

    # -- look ------------------------------------------------------------
    def _style(self):
        families = set(tkfont.families(self.root))
        self.family = next((name for name in ("Ubuntu Sans", "Ubuntu", "Noto Sans", "Cantarell", "DejaVu Sans")
                            if name in families), "TkDefaultFont")
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", background=PANEL, foreground=TEXT, font=self.font(10), bordercolor=LINE,
                        lightcolor=PANEL, darkcolor=PANEL, troughcolor=FIELD, focuscolor=BLUE)
        style.element_create("Hive.tick", "image", self.images.tick(False), ("selected", self.images.tick(True)),
                             sticky="w")
        style.layout("TCheckbutton", [("Checkbutton.focus", {"sticky": "nsew", "children": [
            ("Hive.tick", {"side": "left", "sticky": ""}),
            ("Checkbutton.label", {"side": "left", "sticky": "nsew"})]})])
        style.configure("TCheckbutton", background=PANEL, foreground=TEXT, padding=3)
        style.map("TCheckbutton", background=[("active", PANEL)], foreground=[("disabled", MUTED)])
        for colour in (PANEL, RAISED):
            radius = self.px(14)
            style.element_create(f"Hive{colour}.panel", "image", self.images.box(colour, None, 14, 400), border=radius,
                                 width=2 * radius, height=2 * radius,
                                 sticky="nsew")
            style.layout(f"Hive{colour}.TFrame", [(f"Hive{colour}.panel", {"sticky": "nsew"})])
            style.configure(f"Hive{colour}.TFrame", background=BG)
        for name in ("TCombobox", "TSpinbox"):
            style.configure(name, fieldbackground=FIELD, background=RAISED, foreground=TEXT, arrowcolor=TEXT,
                            padding=5, selectbackground=FIELD, selectforeground=TEXT, insertcolor=TEXT)
            style.map(name, fieldbackground=[("readonly", FIELD)], foreground=[("readonly", TEXT)])
        thumb = self.images.box
        style.element_create("Hive.thumb", "image", thumb(LINE, None, 4), ("disabled", thumb(PANEL, None, 4)),
                             ("active", thumb(GREY, None, 4)), border=self.px(4), width=self.px(10),
                             height=self.px(24), sticky="nsew")
        style.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            ("Hive.thumb", {"expand": "1", "sticky": "nsew"})]})])
        style.configure("Vertical.TScrollbar", background=PANEL, troughcolor=PANEL, bordercolor=PANEL,
                        lightcolor=PANEL, darkcolor=PANEL)
        for option, value in (("background", FIELD), ("foreground", TEXT), ("selectBackground", SELECT),
                              ("selectForeground", TEXT)):
            self.root.option_add(f"*TCombobox*Listbox.{option}", value)

    def font(self, size, bold=False):
        return (self.family, size, "bold" if bold else "normal")

    def _icon(self):
        self.icon = self.logo = None
        try:
            self.icon = tk.PhotoImage(master=self.root, file=str(ROOT_DIR / "assets" / "icon.png"))
            self.logo = self.icon.subsample(max(1, round(11 / self.scale)))
            self.root.iconphoto(True, self.icon)
        except tk.TclError as error:
            log.warning("icon not loaded: %s", error)

    def label(self, parent, text="", size=10, colour=TEXT, bold=False, **options):
        return tk.Label(parent, text=text, bg=parent["bg"], fg=colour, font=self.font(size, bold), **options)

    def button(self, parent, text, command, primary=False, colour=TEXT, size=9, padx=None, pady=None, quiet=False):
        padx, pady = self.px(12) if padx is None else padx, self.px(6) if pady is None else pady
        button = ttk.Button(parent, text=text, command=command, cursor="hand2")
        button.look = (parent["bg"], colour, size, padx, pady, quiet)
        self.emphasise(button, primary)
        return button

    def emphasise(self, button, primary):
        """Show a button as the main action or the open tab, or as an ordinary one."""
        below, colour, size, padx, pady, quiet = button.look
        fill = HONEY if primary else below if quiet else RAISED if below != RAISED else LINE
        over = HONEY_LIGHT if primary else mix(fill, TEXT, .12)
        name = f"{fill}{below}{colour}{size}-{padx}-{pady}.TButton"
        style = ttk.Style(self.root)
        element = f"Hive{fill}{below}.button"
        if element not in style.element_names():
            box = self.images.box
            style.element_create(element, "image", box(fill), ("disabled", box(mix(fill, below, .65))),
                                 ("pressed", box(fill)), ("active", box(over)),
                                 ("focus", box(fill, TEXT if primary else HONEY)), border=self.px(8), padding=0,
                                 width=self.px(16), height=self.px(16), sticky="nsew")
        if name not in self.styles:
            self.styles.add(name)
            style.layout(name, [(element, {"sticky": "nsew", "children": [
                ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})]})])
            style.configure(name, background=below, foreground=INK if primary else colour, anchor="center", width=0,
                            font=self.font(size, primary), padding=(padx, pady))
            style.map(name, background=[], foreground=[("disabled", GREY)])
        button.config(style=name)

    def panel(self, parent, title=None, colour=PANEL):
        """A rounded panel. The returned frame is placed like any other widget."""
        outer = ttk.Frame(parent, style=f"Hive{colour}.TFrame", padding=self.px(5))
        frame = tk.Frame(outer, bg=colour)
        frame.pack(fill="both", expand=True)
        frame.outer, frame.pack, frame.grid, frame.pack_forget = outer, outer.pack, outer.grid, outer.pack_forget
        if title:
            self.label(frame, title, 11, TEXT, True).pack(anchor="w", padx=self.px(11), pady=(self.px(8), self.px(6)))
        return frame

    def cell(self, parent, site, width=34, size=9, active=True, text=None, edge=None):
        """A honeycomb cell in the colour of an AI; empty while it is not connected."""
        colour = SITES.get(site, ("", MUTED))[1]
        image = (self.images.hexagon(width, colour, edge, 3) if active else
                 self.images.hexagon(width, mix(parent["bg"], colour, .1), mix(parent["bg"], colour, .5)))
        return tk.Label(parent, image=image, text=site[:2] if text is None else text, compound="center", bd=0, padx=0,
                        pady=0, highlightthickness=0, bg=parent["bg"], fg=INK if active else mix(MUTED, colour, .5),
                        font=self.font(size, active))

    def scroller(self, parent, height=None):
        """A frame that scrolls when it is taller than its place."""
        canvas = tk.Canvas(parent, bg=parent["bg"], highlightthickness=0, bd=0, height=height or 10, width=10)
        bar = ttk.Scrollbar(parent, command=canvas.yview)
        inner = tk.Frame(canvas, bg=parent["bg"])
        item = canvas.create_window(0, 0, window=inner, anchor="nw")

        def moved(first, last):
            bar.set(first, last)
            if float(first) <= 0 and float(last) >= 1:
                bar.pack_forget()
            elif not bar.winfo_manager():
                bar.pack(side="right", fill="y", before=canvas)

        def wheel(event):
            inside = str(event.widget).startswith(str(canvas))
            if inside and canvas.yview() != (0.0, 1.0):
                canvas.yview_scroll(-1 if event.num == 4 or event.delta > 0 else 1, "units")
        canvas.configure(yscrollcommand=moved, yscrollincrement=self.px(24))
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(item, width=event.width))
        inner.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        for sequence in ("<Button-4>", "<Button-5>", "<MouseWheel>"):
            self.root.bind_all(sequence, wheel, add="+")
        canvas.pack(side="left", fill="both", expand=True)
        return inner

    def entry_box(self, parent, height):
        return tk.Text(parent, height=height, bg=FIELD, fg=TEXT, insertbackground=HONEY, relief="flat", bd=0,
                       highlightthickness=1, highlightbackground=LINE, highlightcolor=HONEY, wrap="word",
                       padx=self.px(12), pady=self.px(8), font=self.font(11), undo=True,
                       selectbackground=SELECT, selectforeground=TEXT)

    def text_area(self, parent, **options):
        """A read-only text field with a scrollbar; its text can be selected."""
        holder = tk.Frame(parent, bg=FIELD)
        area = tk.Text(holder, bg=FIELD, fg=TEXT, relief="flat", bd=0, highlightthickness=0, wrap="word",
                       font=self.font(11), padx=self.px(14), pady=self.px(10), spacing3=self.px(3),
                       insertbackground=TEXT, selectbackground=SELECT, selectforeground=TEXT,
                       state="disabled", cursor="arrow", **options)
        bar = ttk.Scrollbar(holder, command=area.yview)
        area.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        area.pack(side="left", fill="both", expand=True)
        area.bind("<Button-1>", lambda _event: area.focus_set(), add="+")
        return holder, area

    # -- layout ----------------------------------------------------------
    def _build(self):
        pad = self.px(16)
        top = tk.Frame(self.root, bg=BG)
        top.pack(fill="x", padx=pad, pady=(self.px(12), self.px(8)))
        if self.logo:
            tk.Label(top, image=self.logo, bg=BG).pack(side="left", padx=(0, self.px(10)))
        self.label(top, "AI HIVE", 18, TEXT, True).pack(side="left")
        self.label(top, f"sürüm {VERSION}", 9, MUTED).pack(side="left", padx=self.px(10), pady=(self.px(7), 0))
        self.button(top, "Ayarlar", self.open_settings).pack(side="right")
        self.bridge_pill = self.label(top, "", 10, ORANGE, True)
        self.bridge_pill.pack(side="right", padx=pad)
        self._set_bridge(*self.bridge_state)

        self.banner = self.panel(self.root, colour=RAISED)

        self.body = body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True, padx=pad, pady=(0, pad))
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=1)
        left = tk.Frame(body, bg=BG, width=self.px(272))
        centre = tk.Frame(body, bg=BG)
        right = tk.Frame(body, bg=BG, width=self.px(272))
        left.grid(row=0, column=0, sticky="ns")
        centre.grid(row=0, column=1, sticky="nsew", padx=self.px(12))
        right.grid(row=0, column=2, sticky="ns")
        left.pack_propagate(False)
        right.pack_propagate(False)
        self._build_left(left)
        self._build_centre(centre)
        self._build_right(right)

    def _build_left(self, parent):
        card = self.panel(parent, "Yapay zekâlar")
        card.pack(fill="both", expand=True)
        footer = tk.Frame(card, bg=PANEL)
        footer.pack(side="bottom", fill="x", padx=self.px(8), pady=self.px(8))
        middle = tk.Frame(card, bg=PANEL)
        middle.pack(fill="both", expand=True, padx=self.px(4))
        self.agent_list = self.scroller(middle)
        self.agent_hint = self.label(footer, "", 9, MUTED, wraplength=self.px(236), justify="left", anchor="w")
        self.agent_hint.pack(fill="x", pady=(0, self.px(8)))
        self.button(footer, "Firefox eklentisini bağla", self.open_addon_help).pack(fill="x")

    def _build_centre(self, parent):
        # Packed first: when space is short the feed shrinks, never the composer.
        compose = self.compose = self.panel(parent)
        compose.pack(side="bottom", fill="x", pady=(self.px(12), 0))
        card = self.feed_card = self.panel(parent)
        card.pack(fill="both", expand=True)
        tabs = tk.Frame(card, bg=PANEL)
        tabs.pack(fill="x", padx=self.px(10), pady=self.px(10))
        self.tabs, self.pages = {}, {}
        for name, title in (("chat", "Sohbet"), ("compare", "Karşılaştır"), ("project", "Proje")):
            self.tabs[name] = self.button(tabs, title, lambda key=name: self.show_page(key), size=10)
            self.tabs[name].pack(side="left", padx=(0, self.px(6)))
        self.button(tabs, "Dışa aktar", self.export).pack(side="right")
        self.pages["chat"], self.feed = self.text_area(card, width=20, height=5)
        for tag, colour in [("you", HONEY), ("hive", MUTED), *((site, colour) for site, (_, colour, _) in SITES.items())]:
            self.feed.tag_configure(tag, foreground=colour, font=self.font(10, True), spacing1=self.px(8))
        self.feed.tag_configure("mine", background=RAISED, lmargin1=self.px(14), lmargin2=self.px(14),
                                rmargin=self.px(14), lmargincolor=RAISED, rmargincolor=RAISED, spacing1=self.px(2))
        self.feed.tag_configure("muted", foreground=MUTED, font=self.font(9))
        self.feed.tag_configure("bad", foreground=RED, font=self.font(10))
        self.feed.tag_configure("copy", foreground=BLUE, font=self.font(9))
        self.feed.tag_bind("copy", "<Enter>", lambda _event: self.feed.config(cursor="hand2"))
        self.feed.tag_bind("copy", "<Leave>", lambda _event: self.feed.config(cursor="arrow"))
        self.feed.tag_bind("copy", "<Button-1>", self._copy_clicked)
        self._build_compare(card)
        self._build_project(card)

        compose.grid_columnconfigure(0, weight=1)
        self.prompt = self.entry_box(compose, 4)
        self.prompt.grid(row=0, column=0, sticky="nsew", padx=(self.px(12), self.px(8)), pady=(self.px(12), self.px(6)))
        self.prompt.bind("<Control-Return>", lambda _event: (self.send(), "break")[1])
        self.prompt.bind("<Control-a>", lambda _event: (self.prompt.tag_add("sel", "1.0", "end-1c"), "break")[1])
        self.send_button = self.button(compose, "Gönder", self.send, primary=True, size=11, pady=self.px(14))
        self.send_button.grid(row=0, column=1, sticky="ns", padx=(0, self.px(12)), pady=(self.px(12), self.px(6)))
        self.target_info = self.label(compose, "", 9, MUTED, anchor="w")
        self.target_info.grid(row=1, column=0, sticky="w", padx=self.px(14), pady=(0, self.px(10)))
        self.label(compose, "Ctrl+Enter", 9, MUTED).grid(row=1, column=1, pady=(0, self.px(10)))
        self.share, self.share_saving = tk.BooleanVar(self.root, True), False
        ttk.Checkbutton(compose, text="AI'lar birbirinin yanıtını görsün", variable=self.share,
                        command=self.toggle_share).grid(row=2, column=0, columnspan=2, sticky="w",
                                                        padx=self.px(14), pady=(0, self.px(10)))
        self.show_page("chat")
        self.prompt.focus_set()

    def _build_compare(self, card):
        page = self.pages["compare"] = tk.Frame(card, bg=PANEL)
        pick = tk.Frame(page, bg=PANEL)
        pick.pack(fill="x", padx=self.px(12), pady=(0, self.px(8)))
        self.label(pick, "Soru", 9, MUTED).pack(side="left", padx=(0, self.px(8)))
        self.turn_box = ttk.Combobox(pick, state="readonly", font=self.font(10))
        self.turn_box.pack(side="left", fill="x", expand=True)
        self.turn_box.bind("<<ComboboxSelected>>", self._turn_picked)
        judge = tk.Frame(page, bg=PANEL)
        judge.pack(side="bottom", fill="x", padx=self.px(12), pady=self.px(10))
        self.label(judge, "Ortak değerlendirmeyi yapacak AI", 9, MUTED).pack(side="left", padx=(0, self.px(8)))
        self.judge_box = ttk.Combobox(judge, state="readonly", width=16, font=self.font(10))
        self.judge_box.pack(side="left")
        self.judge_button = self.button(judge, "Değerlendir", self.evaluate)
        self.judge_button.pack(side="left", padx=self.px(8))
        self.columns = tk.Frame(page, bg=PANEL)
        self.columns.pack(fill="both", expand=True, padx=self.px(6))

    def _build_project(self, card):
        page = self.pages["project"] = tk.Frame(card, bg=PANEL)
        # Before a project: describe it and choose the team.
        setup = self.project_setup = tk.Frame(page, bg=PANEL)
        row = tk.Frame(setup, bg=PANEL)
        row.pack(side="bottom", fill="x", padx=self.px(12), pady=self.px(10))
        self.project_start = self.button(row, "Projeyi başlat", self.start_project, primary=True, size=11)
        self.project_start.pack(side="left")
        self.limit_box = ttk.Spinbox(row, from_=4, to=400, increment=4, width=5)
        self.limit_box.set(40)
        self.limit_box.pack(side="right")
        self.label(row, "En çok mesaj", 9, MUTED).pack(side="right", padx=(0, self.px(6)))
        self.team_info = self.label(setup, "", 9, MUTED, anchor="w", justify="left")
        self.team_info.pack(side="bottom", fill="x", padx=self.px(12), pady=(self.px(8), 0))
        self.team_info.bind("<Configure>", lambda event: event.widget.config(wraplength=event.width - 4))
        self.label(setup, "Ne yapılsın?", 11, TEXT, True).pack(anchor="w", padx=self.px(12))
        self.goal = self.entry_box(setup, 4)
        self.goal.pack(fill="x", padx=self.px(12), pady=(self.px(6), self.px(14)))
        self.label(setup, "Ekip", 11, TEXT, True).pack(anchor="w", padx=self.px(12))
        advice = self.label(setup, "Her göreve bir veya daha çok AI seç. İlk seçtiğin fikir AI'ı lider olur: planı yazar, "
                            "kodu onaylar.", 9, MUTED, justify="left", anchor="w")
        advice.pack(fill="x", padx=self.px(12), pady=(0, self.px(6)))
        advice.bind("<Configure>", lambda event: event.widget.config(wraplength=event.width - 4))
        holder = tk.Frame(setup, bg=PANEL)
        holder.pack(fill="both", expand=True, padx=self.px(8))
        self.team_list = self.scroller(holder)
        self.team, self.team_signature, self.team_touched = {role: [] for role in ROLES}, None, False
        # During and after a project: who is working, how far it is, and what was written.
        run = self.project_run = tk.Frame(page, bg=PANEL)
        row = tk.Frame(run, bg=PANEL)
        row.pack(side="bottom", fill="x", padx=self.px(12), pady=self.px(10))
        self.project_toggle = self.button(row, "Duraklat", self.toggle_project)
        self.project_toggle.pack(side="left")
        self.project_skip = self.button(row, "Yanıt vermeyeni atla", lambda: self.control_project("skip"))
        self.project_stop = self.button(row, "Bitir", lambda: self.control_project("stop"), colour=RED)
        self.project_stop.pack(side="left", padx=self.px(6))
        self.project_new = self.button(row, "Yeni proje", self.new_project, primary=True)
        self.project_info = self.label(run, "", 11, MUTED, True, anchor="w", justify="left")
        self.project_info.pack(fill="x", padx=self.px(12))
        self.project_info.bind("<Configure>", lambda event: event.widget.config(wraplength=event.width - 4))
        self.section_bar = tk.Frame(run, bg=PANEL)
        self.section_bar.pack(fill="x", padx=self.px(12), pady=self.px(8))
        self.crew = tk.Frame(run, bg=PANEL)
        self.crew.pack(fill="x", padx=self.px(12), pady=(0, self.px(8)))
        holder, self.project_feed = self.text_area(run, width=20, height=5)
        holder.pack(fill="both", expand=True)
        for site, (_, colour, _) in SITES.items():
            self.project_feed.tag_configure(site, foreground=colour, font=self.font(10, True), spacing1=self.px(8))
        self.project_feed.tag_configure("muted", foreground=MUTED, font=self.font(9))
        self.project_dismissed = None

    def _build_right(self, parent):
        task = self.panel(parent, "Görev durumu")
        task.pack(fill="x")
        self.task_list = tk.Frame(task, bg=PANEL)
        self.task_list.pack(fill="x", padx=self.px(14))
        self.stop_button = self.button(task, "Gönderimi durdur", self.stop_all, colour=RED)
        self.stop_button.pack(fill="x", padx=self.px(12), pady=self.px(12))
        link = self.panel(parent, "Bağlantı")
        link.pack(fill="x", pady=self.px(12))
        self.link_info = self.label(link, "", 9, MUTED, justify="left", anchor="w", wraplength=self.px(240))
        self.link_info.pack(fill="x", padx=self.px(14), pady=(0, self.px(12)))
        notes = self.panel(parent, "Bildirimler")
        notes.pack(fill="both", expand=True)
        holder, self.notes = self.text_area(notes, width=10, height=4)
        self.notes.config(bg=PANEL, font=self.font(9), padx=self.px(14), pady=0)
        self.notes.tag_configure("error", foreground=RED)
        self.notes.tag_configure("info", foreground=TEXT)
        self.notes.tag_configure("time", foreground=MUTED)
        holder.pack(fill="both", expand=True, pady=(0, self.px(8)))

    def show_page(self, name):
        for key, page in self.pages.items():
            page.pack_forget()
            self.emphasise(self.tabs[key], key == name)
        self.pages[name].pack(fill="both", expand=True, padx=self.px(2), pady=(0, self.px(2)))
        # The project page has its own text box; two at once would be confusing.
        if name == "project":
            self.compose.pack_forget()
        else:
            self.compose.pack(side="bottom", fill="x", pady=(self.px(12), 0), before=self.feed_card.outer)

    # -- banner ----------------------------------------------------------
    def notify(self, text, colour=TEXT, actions=(), key=None):
        for child in self.banner.winfo_children():
            child.destroy()
        self.banner_key = key
        self.banner_serial = serial = object()
        self.button(self.banner, "Kapat", self.hide_banner, size=9).pack(side="right", padx=self.px(6), pady=self.px(6))
        for title, command in reversed(actions):
            self.button(self.banner, title, command, primary=True).pack(side="right", padx=self.px(3), pady=self.px(6))
        self.label(self.banner, text, 10, colour, justify="left", anchor="w", wraplength=self.px(720)).pack(
            side="left", fill="x", padx=self.px(14), pady=self.px(8))
        self.banner.pack(fill="x", padx=self.px(16), pady=(0, self.px(10)), before=self.body)
        if not actions:
            self.root.after(9000, lambda: self.hide_banner() if self.banner_serial is serial else None)

    def hide_banner(self):
        self.banner_key = None
        self.banner_serial = None
        self.banner.pack_forget()

    def _offer_pairing(self, origins):
        if not origins:
            if self.banner_key and self.banner_key.startswith("pair:"):
                self.hide_banner()
            return
        origin = origins[0]
        if self.banner_key == "pair:" + origin:
            return

        def decide(allow):
            self.hide_banner()
            self.background(lambda: api("/api/pair/decide", {"origin": origin, "allow": allow}))
        self.notify("Firefox'taki AI HIVE eklentisi bu uygulamaya bağlanmak istiyor. "
                    "Eklentiyi sen yüklediysen izin ver.", ORANGE,
                    [("İzin ver", lambda: decide(True)), ("Reddet", lambda: decide(False))], key="pair:" + origin)

    # -- rendering -------------------------------------------------------
    def _render(self):
        self._render_agents()
        self._render_feed()
        self._render_compare()
        self._render_project()
        self._render_side()

    def _chosen(self):
        return [agent for agent in self.agents if agent["site"] not in self.deselected]

    def _extension_online(self):
        return bool(self.status and self.status.get("extension", {}).get("online"))

    def _render_agents(self):
        order = list(SITES)
        rows = []
        for site in order + sorted({a["site"] for a in self.agents} - set(order)):
            rows += [(site, a) for a in self.agents if a["site"] == site and a["status"] != "disconnected"]
        signature = [(site, agent and (agent["id"], agent["label"], agent["role"], agent_status(agent)),
                      site in self.deselected) for site, agent in rows] + [self._extension_online()]
        ready = [a for a in self._chosen() if a["online"]]
        names = ", ".join(a["label"] for a in ready)
        self.target_info.config(text=f"Gönderilecek: {names}" if ready else "Seçili ve bağlı AI yok",
                                fg=MUTED if ready else ORANGE)
        if signature == self.agent_signature:
            return
        self.agent_signature = signature
        for child in self.agent_list.winfo_children():
            child.destroy()
        for site, agent in rows:
            self._agent_row(site, agent)
        present = {site for site, _ in rows}
        self._honeycomb([site for site in order if site not in present], bool(rows))
        connected = sum(1 for _, agent in rows if agent and agent["online"])
        self.agent_hint.config(text=(
            "Mesajın işaretli AI'lara gider. Sekmeleri Firefox'ta açık tut." if connected else
            "Açık AI sekmesi hazır değil. Nedeni adının altında yazıyor." if any(agent for _, agent in rows) else
            "Eklenti yüklü. Şimdi bir AI sitesini Firefox'ta aç ve oturum aç." if self._extension_online() else
            "Eklenti bulunamadı. Önce eklentiyi yükle, sonra AI sitesini Firefox'ta açıp oturum aç."))

    def _agent_row(self, site, agent):
        row = tk.Frame(self.agent_list, bg=PANEL)
        row.pack(fill="x", pady=self.px(5))
        row.grid_columnconfigure(2, weight=1)
        chosen = tk.BooleanVar(self.root, site not in self.deselected)
        box = ttk.Checkbutton(row, variable=chosen, command=lambda: self.choose(site, chosen.get()))
        box.variable = chosen           # keep a reference, or Tk shows a mixed state
        box.grid(row=0, column=0, rowspan=2, padx=(self.px(4), 0))
        self.cell(row, site, active=agent["online"]).grid(row=0, column=1, rowspan=2, padx=(0, self.px(8)))
        text, colour = agent_status(agent)
        name = agent["label"] + (f", {agent['role']}" if agent["role"] != "Genel" else "")
        self.label(row, name, 11, TEXT, True, anchor="w").grid(row=0, column=2, sticky="w")
        self.label(row, text, 9, colour, anchor="w", justify="left", wraplength=self.px(108)).grid(
            row=1, column=2, sticky="w")
        self.button(row, "Düzenle", lambda: self.edit_agent(agent), size=8, padx=self.px(4), pady=self.px(3),
                    quiet=True).grid(
            row=0, column=3, rowspan=2)

    def _honeycomb(self, sites, more):
        """The AIs without an open tab. A click opens the site in Firefox."""
        if not sites:
            return
        self.label(self.agent_list, "Açmak için tıkla" if not more else "Eklemek için tıkla", 9, MUTED).pack(
            anchor="w", padx=self.px(6), pady=(self.px(10) if more else 0, self.px(6)))
        comb = tk.Frame(self.agent_list, bg=PANEL)
        comb.pack(fill="x")
        width, gap = self.px(74), self.px(3)
        step, x, y, count = width + gap, 0, 0, 0
        canvas = tk.Canvas(comb, bg=PANEL, highlightthickness=0, bd=0, width=step * 3)
        canvas.pack(anchor="w", padx=self.px(2))
        for site in sites:
            colour = SITES[site][1]
            plain = self.images.hexagon(74, mix(PANEL, colour, .1), mix(PANEL, colour, .45))
            over = self.images.hexagon(74, mix(PANEL, colour, .3), colour)
            left = x * step + (step // 2 if y % 2 else 0)
            top = int(y * step * .866)
            tag = f"cell{count}"
            picture = canvas.create_image(left, top, image=plain, anchor="nw", tags=tag)
            canvas.create_text(left + width // 2, top + int(width * .577), text=site, fill=mix(colour, TEXT, .35),
                               font=self.font(9, True), tags=tag)
            canvas.tag_bind(tag, "<Enter>", lambda _event, item=picture, image=over: (
                canvas.itemconfigure(item, image=image), canvas.config(cursor="hand2")))
            canvas.tag_bind(tag, "<Leave>", lambda _event, item=picture, image=plain: (
                canvas.itemconfigure(item, image=image), canvas.config(cursor="")))
            canvas.tag_bind(tag, "<Button-1>", lambda _event, url=SITES[site][0]: self.open_firefox(url))
            count, x = count + 1, x + 1
            if x == (2 if y % 2 else 3) and count < len(sites):
                x, y = 0, y + 1
        canvas.config(height=int(y * step * .866 + width * 1.16) + 2)

    def _copy_mark(self, widget, text):
        tag = f"copy{len(self.copy_targets)}"
        self.copy_targets[tag] = text
        widget.insert("end", "   Kopyala", ("copy", tag))

    def _copy_clicked(self, event):
        for tag in self.feed.tag_names(f"@{event.x},{event.y}"):
            if tag in self.copy_targets:
                self.copy(self.copy_targets[tag])

    def copy(self, text):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.notify("Panoya kopyalandı.", GREEN)

    def _render_feed(self):
        signature = [(t["id"], [(a, e["state"], len(e["answers"])) for a, e in t["recipients"].items()])
                     for t in self.turns]
        if signature == self.feed_signature:
            return
        first, self.feed_signature = self.feed_signature is None, signature
        feed = self.feed
        top, bottom = feed.yview()
        line = feed.index("@0,0")
        feed.config(state="normal")
        for tag in self.copy_targets:
            feed.tag_delete(tag)
        self.copy_targets = {}
        feed.delete("1.0", "end")
        if not self.turns:
            feed.insert("end", "Bir soru yaz, aynı anda birden fazla yapay zekâya gönder.\n", "hive")
            feed.insert("end", "Yanıtlar burada ayrı ayrı görünür. Yan yana görmek için Karşılaştır sekmesini aç. "
                               "Tek bir AI'a yazmak için mesaja @claude gibi adını ekleyebilirsin.\n", "muted")
        for turn in self.turns:
            stamp = datetime.fromtimestamp(turn["time"]).strftime("%d.%m.%Y %H:%M")
            if turn["kind"] in ("evaluation", "project"):
                feed.insert("end", turn["text"] if turn["kind"] == "project" else "Ortak değerlendirme istendi", "you")
                feed.insert("end", f"   {stamp}\n", "muted")
            elif turn["text"]:
                feed.insert("end", "Sen" + (" (web sayfasında)" if turn["kind"] == "web" else ""), "you")
                feed.insert("end", f"   {stamp}", "muted")
                self._copy_mark(feed, turn["text"])
                feed.insert("end", "\n")
                feed.insert("end", turn["text"] + "\n", "mine")
            for entry in turn["recipients"].values():
                tag = entry["site"] if entry["site"] in SITES else "hive"
                for number, answer in enumerate(entry["answers"]):
                    feed.image_create("end", image=self.images.hexagon(13, SITES.get(entry["site"], ("", MUTED))[1]))
                    feed.tag_add(tag, "end-2c")     # the space above belongs to the first character
                    feed.insert("end", "  " + entry["label"], tag)
                    if number:
                        feed.insert("end", "   diğer yanıtları gördükten sonra", "muted")
                    self._copy_mark(feed, answer)
                    feed.insert("end", "\n" + answer + "\n")
                if entry["state"] != "answered":
                    text = STATES[entry["state"]][0] + (f": {entry['reason']}" if entry["reason"] else "")
                    feed.insert("end", entry["label"], tag)
                    feed.insert("end", f"   {text}\n", "bad" if entry["state"] == "failed" else "muted")
            feed.insert("end", "\n")
        feed.config(state="disabled")
        # Follow new messages only if the reader was already at the end.
        if first or bottom >= 0.999:
            feed.see("end")
        else:
            feed.yview(line)

    def _render_compare(self):
        turns = [t for t in reversed(self.turns) if t["recipients"] and t["kind"] not in ("evaluation", "project")]
        ids = [t["id"] for t in turns]
        if self.compare_choice not in ids:
            self.compare_choice = None
        turn = next((t for t in turns if t["id"] == self.compare_choice), turns[0] if turns else None)
        self.compare_ids = ids
        titles = [turn_title(t) for t in turns]
        if list(self.turn_box["values"]) != titles:
            self.turn_box["values"] = titles
        if turn:
            self.turn_box.current(ids.index(turn["id"]))
        else:
            self.turn_box.set("")
        online = [a for a in self.agents if a["online"]]
        self.judges = {f"{a['label']}" if sum(b["label"] == a["label"] for b in online) == 1
                       else f"{a['label']} ({a['id'][:4]})": a["id"] for a in online}
        self.judge_box["values"] = list(self.judges)
        if self.judge_box.get() not in self.judges:
            self.judge_box.set(next(iter(self.judges), ""))
        answered = sum(1 for e in turn["recipients"].values() if e["answers"]) if turn else 0
        self.judge_button.config(state="normal" if answered >= 2 and self.judges else "disabled")
        signature = turn and (turn["id"], [(a, e["state"], e["reason"], len(e["answers"]))
                                           for a, e in turn["recipients"].items()])
        if signature == self.compare_signature and self.columns.winfo_children():
            return
        self.compare_signature, self.compare_turn = signature, turn and turn["id"]
        for child in self.columns.winfo_children():
            child.destroy()
        for index in range(12):
            self.columns.grid_columnconfigure(index, weight=0, uniform="")
        if not turn:
            self.label(self.columns, "Karşılaştırılacak bir sohbet yok. Önce iki AI'a soru gönder.", 10, MUTED).grid(
                padx=self.px(12), pady=self.px(20))
            return
        self.columns.grid_rowconfigure(0, weight=1)
        for index, entry in enumerate(turn["recipients"].values()):
            self.columns.grid_columnconfigure(index, weight=1, uniform="answers")
            column = tk.Frame(self.columns, bg=FIELD, highlightthickness=1, highlightbackground=LINE)
            column.grid(row=0, column=index, sticky="nsew", padx=self.px(4))
            head = tk.Frame(column, bg=FIELD)
            head.pack(fill="x", padx=self.px(10), pady=(self.px(8), 0))
            self.label(head, entry["label"], 11, SITES.get(entry["site"], ("", TEXT))[1], True).pack(side="left")
            answer = (entry["answers"] or [""])[0]
            for later in entry["answers"][1:]:
                answer += "\n\n── Diğer yanıtları gördükten sonra ──\n\n" + later
            if answer:
                self.button(head, "Kopyala", lambda value=answer: self.copy(value), padx=self.px(7),
                            pady=self.px(2)).pack(side="right")
            text, colour = STATES[entry["state"]]
            self.label(column, text + (f": {entry['reason']}" if entry["reason"] else ""), 9, colour,
                       wraplength=self.px(200), justify="left").pack(anchor="w", padx=self.px(10))
            holder, area = self.text_area(column, width=10, height=5)
            area.config(font=self.font(10), padx=self.px(10), state="normal")
            area.insert("end", answer)
            area.config(state="disabled")
            holder.pack(fill="both", expand=True)

    def _render_project(self):
        project = self.project
        state = project["state"] if project else None
        is_open = state in ("running", "paused")
        showing = bool(project) and (is_open or project["id"] != self.project_dismissed)
        wanted, other = (self.project_run, self.project_setup) if showing else (self.project_setup, self.project_run)
        if not wanted.winfo_manager():
            other.pack_forget()
            wanted.pack(fill="both", expand=True)
        self._render_team()
        seen = project and (project["id"], state, project["reason"])
        if seen != self.project_state:
            before, self.project_state = self.project_state, seen
            if self.banner_key == "project":
                self.hide_banner()
            if before and project and before[0] == project["id"]:
                if state == "done":
                    self.notify("Proje tamamlandı.", GREEN, [("Projeyi gör", lambda: self.show_page("project"))], key="project")
                elif state == "paused" and project["reason"] != "Sen duraklattın":
                    self.notify("Proje duraklatıldı: " + project["reason"], ORANGE,
                                [("Projeyi gör", lambda: self.show_page("project"))], key="project")
        shown = project and (project["id"], state, project["reason"], project["step"], project["section"],
                             project["fixes"], project["sent"], project["allowed"], len(project["steps"]),
                             sorted(project["waiting"]))
        if shown == self.project_shown:
            return
        grown = not (shown and self.project_shown) or shown[0] != self.project_shown[0] or shown[8] != self.project_shown[8]
        self.project_shown = shown
        if project:
            self._render_progress(project, state, is_open)
        if not grown:
            return
        feed = self.project_feed
        bottom, line = feed.yview()[1], feed.index("@0,0")
        feed.config(state="normal")
        for child in feed.winfo_children():
            child.destroy()
        feed.delete("1.0", "end")
        for item in project["steps"] if project else ():
            feed.window_create("end", window=self.cell(feed, item["site"], 26, 8), padx=self.px(2))
            feed.insert("end", "  " + item["label"], item["site"])
            feed.insert("end", f"   {item['title']}   ", "muted")
            feed.window_create("end", window=self.button(
                feed, "Kopyala", lambda value=item["text"]: self.copy(value), size=8, padx=self.px(6), pady=0))
            feed.insert("end", "\n" + item["text"] + "\n\n")
        feed.config(state="disabled")
        if bottom >= 0.999:
            feed.see("end")
        else:
            feed.yview(line)

    def _render_progress(self, project, state, is_open):
        """Status line, one bar per section, and the team with the AIs at work in full colour."""
        people = project["people"]
        text, colour = PROJECT_STATES[state]
        if project["reason"] and state == "paused":
            text += ": " + project["reason"]
        elif state == "running":
            names = ", ".join(people[int(index)]["label"] for index in project["waiting"])
            text = f"{names} yazıyor" if names else text
        self.project_info.config(text=f"{text}   ({project['sent']}/{project['allowed']} mesaj)", fg=colour)
        self.project_toggle.config(text="Devam et" if state == "paused" else "Duraklat")
        self.emphasise(self.project_toggle, state == "paused")
        for button, wanted in ((self.project_toggle, is_open), (self.project_skip, project.get("skippable") and
                               state == "paused"), (self.project_stop, is_open), (self.project_new, not is_open)):
            button.pack_forget()
            if wanted:
                button.pack(side="left", padx=(0, self.px(6)))

        for child in (*self.section_bar.winfo_children(), *self.crew.winfo_children()):
            child.destroy()
        now = project["section"]
        planning = project["step"] in ("ideas", "plan")
        titles = project["sections"] + [""] * (now - len(project["sections"])) if not planning else []
        for column in range(13):
            self.section_bar.grid_columnconfigure(column, weight=0, uniform="")
        for column, title in enumerate(titles):
            done = column + 1 < now or state == "done"
            current = column + 1 == now and not done
            self.section_bar.grid_columnconfigure(column, weight=1, uniform="sections")
            fill = HONEY if done else mix(PANEL, HONEY, .55) if current else RAISED
            tk.Frame(self.section_bar, bg=fill, height=self.px(6)).grid(
                row=0, column=column, sticky="ew", padx=(0, self.px(4)))
            if len(titles) <= 6 or current:
                wide = 1 if len(titles) <= 6 else min(4, len(titles) - column)
                self.label(self.section_bar, f"{column + 1}. {title}" if title else f"{column + 1}. bölüm", 9,
                           TEXT if current else MUTED, current, anchor="w", width=1).grid(
                    row=1, column=column, columnspan=wide, sticky="ew", pady=(self.px(3), 0))
        working = [int(index) for index in project["waiting"]] if is_open else []
        doing = set(workers(project, project["step"]))
        for role, title in ROLES.items():
            if not project["roles"][role]:
                continue
            group = tk.Frame(self.crew, bg=PANEL)
            group.pack(side="left", padx=(0, self.px(18)))
            own = role == {"design": "designer", "code": "coder"}.get(project["step"], "planner")
            self.label(group, title, 9, TEXT if own and is_open else MUTED, own and is_open).pack(
                side="left", padx=(0, self.px(6)))
            for index in project["roles"][role]:
                busy = own and index in working and index in doing
                self.cell(group, people[index]["site"], 32, 8, active=busy).pack(side="left", padx=self.px(1))

    def _render_team(self):
        """One row for each connected AI, with the three roles to switch on."""
        online = [a for a in self.agents if a["online"]]
        ids = [a["id"] for a in online]
        for role in ROLES:
            self.team[role] = [aid for aid in self.team[role] if aid in ids]
        if not self.team_touched and len(online) >= 2:
            # A start that works: ChatGPT plans, Claude codes, or else the first two that are there.
            def pick(site, other=None):
                free = [a for a in online if a["id"] != other]
                return next((a["id"] for a in free if a["site"] == site), free[0]["id"])
            coder = pick("Claude")
            self.team = {"planner": [pick("ChatGPT", coder)], "designer": [], "coder": [coder]}
        team = self.team
        members = {aid for chosen in team.values() for aid in chosen}
        ready = bool(team["planner"] and team["coder"] and len(members) >= 2)
        self.project_start.config(state="normal" if ready else "disabled")
        if len(online) < 2:
            hint = "Proje için en az iki AI bağlı olmalı. Soldaki peteklerden birini aç ve oturum aç."
        elif not ready:
            hint = "En az bir fikir ve bir kod AI'ı seç; ikisi ayrı AI olsun."
        else:
            each = len(team["planner"]) + len(team["designer"]) + len(team["coder"])
            hint = (f"Bu ekip bölüm başına en az {each} mesaj harcar; her düzeltme {len(team['coder']) + 1} mesaj daha "
                    "ekler. Sınıra gelince proje durur ve sana sorar.")
        self.team_info.config(text=hint, fg=MUTED if ready else ORANGE)
        signature = [(a["id"], a["label"], [(role, team[role].index(a["id"]) if a["id"] in team[role] else None)
                                            for role in ROLES]) for a in online]
        if signature == self.team_signature:
            return
        self.team_signature = signature
        for child in self.team_list.winfo_children():
            child.destroy()
        for agent in online:
            row = tk.Frame(self.team_list, bg=PANEL)
            row.pack(fill="x", pady=self.px(3))
            chosen = agent["id"] in members
            self.cell(row, agent["site"], 32, 9, active=chosen).pack(side="left", padx=(self.px(4), self.px(10)))
            self.label(row, agent["label"], 11, TEXT if chosen else MUTED, chosen).pack(side="left")
            for role, title in reversed(ROLES.items()):
                picked = agent["id"] in team[role]
                lead = role == "planner" and picked and team[role][0] == agent["id"]
                toggle = self.button(row, "Lider" if lead else title, lambda r=role, a=agent["id"]: self.assign(r, a),
                                     primary=picked, padx=self.px(7))
                toggle.config(width=7)
                toggle.pack(side="right", padx=self.px(3))

    def assign(self, role, aid):
        self.team_touched = True
        chosen = self.team[role]
        (chosen.remove if aid in chosen else chosen.append)(aid)
        self._render_team()

    def new_project(self):
        self.project_dismissed = self.project and self.project["id"]
        self._render_project()
        self.goal.focus_set()

    def _turn_picked(self, _event=None):
        self.turn_box.selection_clear()
        index = self.turn_box.current()
        if 0 <= index < len(self.compare_ids):
            self.compare_choice = self.compare_ids[index]
            self._render_compare()

    def _render_side(self):
        turn = self.turns[-1] if self.turns else None
        rows = [(e["label"], *STATES[e["state"]]) for e in turn["recipients"].values()] if turn else []
        if rows != getattr(self, "task_signature", None):
            self.task_signature = rows
            for child in self.task_list.winfo_children():
                child.destroy()
            if not rows:
                self.label(self.task_list, "Gönderilmiş görev yok", 10, MUTED).pack(anchor="w")
            for name, text, colour in rows:
                self.label(self.task_list, name, 10, TEXT, True).pack(anchor="w")
                self.label(self.task_list, "●  " + text, 9, colour).pack(anchor="w", pady=(0, self.px(6)))
        busy = any(e["state"] in ("queued", "delivering", "submitted", "answering")
                   for t in self.turns for e in t["recipients"].values())
        self.stop_button.config(state="normal" if busy else "disabled")
        sharing = bool(self.status and self.status["settings"].get("share_answers"))
        if self.share.get() != sharing and not self.share_saving:
            self.share.set(sharing)

        online = sum(1 for a in self.agents if a["online"])
        versions = {a["extension_version"] or "1.x" for a in self.agents if a["status"] != "disconnected"}
        if self._extension_online():
            versions.add(self.status["extension"]["version"])
        versions = sorted(versions)
        lines = [f"Adres: {HOST}:{PORT}",
                 f"Bridge: {self.status['version']} (PID {self.pid})" if self.status else "Bridge: kapalı",
                 "Eklenti: " + (", ".join(versions) + " bağlı" if versions else "bulunamadı"),
                 f"Hazır AI sekmesi: {online}"]
        if self.status and not self.status["settings"]["enabled"]:
            lines.append("Mesaj gönderimi Ayarlar'dan kapatılmış")
        if versions and versions != [VERSION]:
            lines.append("Eklenti sürümü farklı. Firefox'ta eklentiyi yeniden yükle.")
        self.link_info.config(text="\n".join(lines))
        if self.events != getattr(self, "events_shown", None):
            self.events_shown = self.events
            self.notes.config(state="normal")
            self.notes.delete("1.0", "end")
            for event in reversed(self.events):
                self.notes.insert("end", datetime.fromtimestamp(event["time"]).strftime("%H:%M  "), "time")
                self.notes.insert("end", event["text"] + "\n", event["level"])
            if not self.events:
                self.notes.insert("end", "Bildirim yok", "time")
            self.notes.config(state="disabled")

    # -- actions ---------------------------------------------------------
    def choose(self, site, chosen):
        (self.deselected.discard if chosen else self.deselected.add)(site)
        self._save_ui()
        self._render_agents()
        selected = [agent["id"] for agent in self._chosen()]
        self.background(lambda: api("/api/settings", {"selected": selected}))

    def toggle_share(self):
        self.share_saving, wanted = True, self.share.get()

        def done(_result):
            self.share_saving = False

        def failed(error):
            self.share_saving = False
            self._show_failure(error)
        self.background(lambda: api("/api/settings", {"share_answers": wanted}), done, failed)

    def send(self):
        text = self.prompt.get("1.0", "end").strip()
        if not text:
            return
        if self.status is None:
            self.notify("Bridge çalışmıyor. Mesajın gönderilmedi ve kutuda duruyor.", RED)
            return
        if not self.status["settings"]["enabled"]:
            self.notify("Mesaj gönderimi kapalı. Ayarlar'dan açabilirsin.", ORANGE, [("Ayarlar", self.open_settings)])
            return
        targets = [agent["id"] for agent in self._chosen() if agent["online"]]
        self.send_button.config(state="disabled")

        def done(result):
            self.send_button.config(state="normal")
            if not result["recipients"]:
                self.notify("Gönderilmedi: bağlı ve seçili bir AI yok. Mesajın kutuda duruyor.", ORANGE,
                            [("Eklentiyi bağla", self.open_addon_help)])
                return
            if self.prompt.get("1.0", "end").strip() == text:
                self.prompt.delete("1.0", "end")
            self.feed.see("end")

        def failed(error):
            self.send_button.config(state="normal")
            self._show_failure(error)
        self.background(lambda: api("/api/broadcast", {"text": text, "targets": targets}), done, failed)

    def evaluate(self):
        judge = self.judges.get(self.judge_box.get())
        if not judge or not self.compare_turn:
            return
        turn = self.compare_turn
        self.background(lambda: api("/api/evaluate", {"turn_id": turn, "agent_id": judge}),
                        lambda _result: self.show_page("chat"))

    def start_project(self):
        goal = self.goal.get("1.0", "end").strip()
        if not goal:
            self.notify("Önce ne yapılacağını yaz.", ORANGE)
            return
        if not (self.status and self.status["settings"]["enabled"]):
            self.notify("Mesaj gönderimi kapalı veya Bridge çalışmıyor. Proje başlatılmadı.", ORANGE)
            return
        data = {"goal": goal, "limit": self.limit_box.get(),
                **{role: list(chosen) for role, chosen in self.team.items()}}
        self.project_start.config(state="disabled")

        def done(_result):
            if self.goal.get("1.0", "end").strip() == goal:
                self.goal.delete("1.0", "end")

        def failed(error):
            self.project_start.config(state="normal")
            self._show_failure(error)
        self.background(lambda: api("/api/project/start", data), done, failed)

    def toggle_project(self):
        if self.project:
            self.control_project("continue" if self.project["state"] == "paused" else "pause")

    def control_project(self, action):
        self.background(lambda: api("/api/project/control", {"action": action}))

    def stop_all(self):
        self.background(lambda: api("/api/cancel", {}), lambda _result: self.notify(
            "Bekleyen gönderimler iptal edildi.", GREEN))

    def export(self):
        project = self.project if self.pages["project"].winfo_manager() else None
        if not (project or self.history):
            self.notify("Dışa aktarılacak mesaj yok.", ORANGE)
            return
        path = filedialog.asksaveasfilename(parent=self.root, defaultextension=".md", initialfile="ai-hive-proje.md" if project else "ai-hive-sohbet.md",
                                            filetypes=[("Markdown", "*.md"), ("JSON", "*.json")])
        if not path:
            return
        try:
            content = (json.dumps(project or self.history, ensure_ascii=False, indent=2)
                       if path.lower().endswith(".json")
                       else project_markdown(project) if project else export_markdown(self.history))
            Path(path).write_text(content, encoding="utf-8")
            self.notify(f"Kaydedildi: {path}", GREEN)
        except OSError as error:
            self.notify(f"Dosya kaydedilemedi: {error.strerror}", RED)

    def launch(self, *command):
        """Start another program without tying its life to this window."""
        if not shutil.which(command[0]):
            self.notify(f"{command[0]} bulunamadı.", RED)
            return
        try:
            subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as error:
            self.notify(f"{command[0]} açılamadı: {error.strerror}", RED)

    def open_firefox(self, url):
        self.launch("firefox", url)

    # -- dialogs ---------------------------------------------------------
    def dialog(self, title):
        window = tk.Toplevel(self.root, bg=PANEL, padx=self.px(20), pady=self.px(16))
        window.title(title)
        window.transient(self.root)
        window.resizable(False, False)
        window.bind("<Escape>", lambda _event: window.destroy())
        window.geometry(f"+{self.root.winfo_rootx() + self.px(160)}+{self.root.winfo_rooty() + self.px(40)}")
        return window

    def heading(self, parent, text):
        self.label(parent, text, 11, TEXT, True).pack(anchor="w", pady=(self.px(12), self.px(4)))

    def edit_agent(self, agent):
        window = self.dialog(f"{agent['site']} oturumu")
        fields = {}
        for key, title, value in (("label", "Görünen ad", agent["label"]),
                                  ("role", "Görev (mesajların başına eklenir)",
                                   "" if agent["role"] == "Genel" else agent["role"])):
            self.label(window, title, 9, MUTED).pack(anchor="w")
            fields[key] = tk.Entry(window, width=40, bg=FIELD, fg=TEXT, insertbackground=TEXT, relief="flat",
                                   font=self.font(11), highlightthickness=1, highlightbackground=LINE,
                                   highlightcolor=BLUE)
            fields[key].insert(0, value)
            fields[key].pack(fill="x", pady=(self.px(2), self.px(10)), ipady=self.px(5))

        def save(_event=None):
            data = {"id": agent["id"], **{key: field.get() for key, field in fields.items()}}
            window.destroy()
            self.background(lambda: api("/api/agent/profile", data))
        window.bind("<Return>", save)
        self.button(window, "Kaydet", save, primary=True).pack(anchor="e")
        fields["label"].focus_set()

    def open_addon_help(self):
        if self.addon_window and self.addon_window.winfo_exists():
            self.addon_window.lift()
            return
        window = self.addon_window = self.dialog("Firefox eklentisini bağla")
        manifest = extension_dir() / "manifest.json"
        steps = (
            ("1. Firefox'un eklenti sayfasını aç.", "Sayfa açılmazsa kopyaladığın adresi adres çubuğuna yapıştır.",
             [("Sayfayı aç", lambda: self.open_firefox(ADDON_PAGE)), ("Adresi kopyala", lambda: self.copy(ADDON_PAGE))]),
            ("2. Geçici Eklenti Yükle'ye bas ve bu dosyayı seç.", str(manifest),
             [("Dosya yolunu kopyala", lambda: self.copy(str(manifest)))]),
            ("3. AI sitelerini aç ve oturum açık olsun.",
             "Sol listede durum \"Bağlı ve hazır\" olunca mesaj gönderebilirsin.", []),
        )
        for title, detail, actions in steps:
            self.heading(window, title)
            self.label(window, detail, 9, MUTED, wraplength=self.px(460), justify="left").pack(anchor="w")
            if actions:
                row = tk.Frame(window, bg=PANEL)
                row.pack(anchor="w", pady=self.px(6))
                for text, command in actions:
                    self.button(row, text, command).pack(side="left", padx=(0, self.px(6)))
        self.label(window, "Firefox geçici eklentileri kapanışta kaldırır. Firefox'u yeniden açınca 1. ve 2. adımı "
                           "tekrarla. Kalıcı kurulum için eklentinin Mozilla tarafından imzalanması gerekir.",
                   9, ORANGE, wraplength=self.px(460), justify="left").pack(anchor="w", pady=self.px(12))

    def open_settings(self):
        if self.settings_window and self.settings_window.winfo_exists():
            self.settings_window.lift()
            return
        window = self.settings_window = self.dialog("Ayarlar")
        current = self.status["settings"] if self.status else {}
        enabled = tk.BooleanVar(window, current.get("enabled", True))
        share = tk.BooleanVar(window, current.get("share_answers", True))
        relay = tk.BooleanVar(window, current.get("auto_send", False))
        mode = tk.StringVar(window, MODES[current.get("mode", "broadcast")])
        rounds = tk.StringVar(window, str(current.get("share_rounds", 1)))
        keep = tk.BooleanVar(window, current.get("save_history", True))
        stop_bridge = tk.BooleanVar(window, self.ui.get("stop_bridge_on_exit", True))
        window.variables = (enabled, share, relay, mode, rounds, keep, stop_bridge)

        self.heading(window, "Mesajlar")
        ttk.Checkbutton(window, text="Mesaj gönderimi açık", variable=enabled).pack(anchor="w")
        ttk.Checkbutton(window, text="AI'lar birbirinin yanıtını görsün", variable=share).pack(anchor="w")
        self.label(window, "Bir soruya iki veya daha çok AI yanıt verince her birine diğerlerinin yanıtı gönderilir. "
                           "Her tur, her hesapta bir mesaj daha harcar.",
                   9, MUTED, wraplength=self.px(440), justify="left").pack(anchor="w", padx=self.px(24))
        grid = tk.Frame(window, bg=PANEL)
        grid.pack(anchor="w", padx=self.px(24), pady=self.px(6))
        self.label(grid, "Tur sayısı", 10, MUTED).pack(side="left", padx=(0, self.px(12)))
        ttk.Spinbox(grid, textvariable=rounds, from_=1, to=5, width=6).pack(side="left")
        ttk.Checkbutton(window, text="AI sitesinde yazdığım soruları diğer AI'lara da gönder", variable=relay).pack(anchor="w")
        grid = tk.Frame(window, bg=PANEL)
        grid.pack(anchor="w", padx=self.px(24), pady=self.px(6))
        self.label(grid, "Gönder", 10, MUTED).pack(side="left", padx=(0, self.px(12)))
        ttk.Combobox(grid, textvariable=mode, values=list(MODES.values()), state="readonly",
                     width=24).pack(side="left")

        self.heading(window, "Geçmiş")
        row = tk.Frame(window, bg=PANEL)
        row.pack(fill="x")
        ttk.Checkbutton(row, text="Sohbet geçmişini bu bilgisayarda sakla", variable=keep).pack(side="left")
        self.button(row, "Geçmişi sil", self.clear_history, colour=RED).pack(side="right")

        self.heading(window, "Bridge")
        row = tk.Frame(window, bg=PANEL)
        row.pack(fill="x")
        ttk.Checkbutton(row, text="Uygulama kapanınca Bridge'i de durdur", variable=stop_bridge).pack(side="left")
        self.button(row, "Log dosyasını aç", lambda: self.launch("xdg-open", str(bridge_log()))).pack(side="right")
        self.button(row, "Yeniden başlat", self.restart_bridge).pack(side="right", padx=self.px(6))

        self.heading(window, "Güncelleme")
        row = tk.Frame(window, bg=PANEL)
        row.pack(fill="x")
        self.label(row, f"Kurulu sürüm {VERSION}", 10, MUTED).pack(side="left")
        self.button(row, "Güncellemeyi denetle", lambda: self.check_updates(True)).pack(side="right")

        def save():
            try:
                data = {"share_rounds": int(rounds.get())}
            except ValueError:
                messagebox.showerror("AI HIVE", "Tur sayısı alanına sayı yaz.", parent=window)
                return
            data.update(enabled=enabled.get(), share_answers=share.get(), auto_send=relay.get(), save_history=keep.get(),
                        mode=next(key for key, title in MODES.items() if title == mode.get()),
                        selected=[agent["id"] for agent in self._chosen()])
            self.ui["stop_bridge_on_exit"] = stop_bridge.get()
            self._save_ui()
            window.destroy()
            self.background(lambda: api("/api/settings", data), lambda _result: self.notify("Ayarlar kaydedildi.", GREEN))
        buttons = tk.Frame(window, bg=PANEL)
        buttons.pack(fill="x", pady=(self.px(18), 0))
        self.button(buttons, "Kaydet", save, primary=True).pack(side="right")
        self.button(buttons, "Vazgeç", window.destroy).pack(side="right", padx=self.px(6))

    def clear_history(self):
        if messagebox.askyesno("AI HIVE", "Bütün sohbet geçmişi silinsin mi? Bu geri alınamaz.",
                               parent=self.settings_window or self.root, default="no"):
            self.background(lambda: api("/api/history/clear", {}), lambda _result: self.notify("Geçmiş silindi.", GREEN))

    def restart_bridge(self):
        self.start_bridge(lifecycle.restart)

    def _extension_synced(self, result):
        if result[1]:
            self.notify(f"Firefox eklentisi hazırlandı: {result[0]}", GREEN,
                        [("Nasıl yüklenir?", self.open_addon_help)])

    def _extension_failed(self, error):
        self.notify(f"Firefox eklentisi hazırlanamadı: {error}", RED)

    # -- updates ---------------------------------------------------------
    def _updater(self, *arguments):
        """Run the updater and return its result; raises with a readable message."""
        process = subprocess.run([sys.executable, str(ROOT_DIR / "updater.py"), *arguments],
                                 capture_output=True, text=True, timeout=240, check=False)
        try:
            result = json.loads(process.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            raise ApiError("Güncelleyici yanıt vermedi") from None
        if process.returncode:
            raise ApiError(result.get("error") or "Bilinmeyen hata")
        return result

    def check_updates(self, manual=False):
        if ROOT_DIR != install_dir().resolve():
            if manual:
                self.notify("Uygulama kaynak klasöründen çalışıyor; güncelleme yalnızca kurulu sürümde yapılır.", ORANGE)
            return

        def done(result):
            if result["available"]:
                self.notify(f"Yeni sürüm var: {result['latest']} (kurulu: {result['current']})", GREEN,
                            [("Şimdi güncelle", self.apply_update)], key="update")
            elif manual:
                self.notify(f"AI HIVE güncel ({result['current']}).", GREEN)

        def failed(error):
            if manual:
                self.notify("Güncelleme denetlenemedi. İnternet bağlantını kontrol et.", ORANGE)
        self.background(lambda: self._updater("--check"), done, failed)

    def apply_update(self):
        self.notify("Güncelleniyor. Pencere birazdan yeniden açılacak…", BLUE, key="update")

        def done(result):
            if result["updated"]:
                self.restart()
            else:
                self.notify(f"AI HIVE zaten güncel ({result['current']}).", GREEN)
        self.background(self._updater, done, lambda error: self.notify(
            f"Güncelleme yapılamadı, mevcut sürüm korunuyor. {error}", RED))

    # -- window ----------------------------------------------------------
    def show_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def restart(self):
        self.restart_after_close = True
        self.close()

    def close(self):
        if self.closing:
            return
        self.closing = True
        self.root.destroy()

    def finish(self):
        """After the window is gone: stop the bridge that this window started."""
        if self.manage_bridge and self.started_bridge and not self.restart_after_close and \
                self.ui.get("stop_bridge_on_exit", True):
            try:
                lifecycle.stop()
            except lifecycle.BridgeError as error:
                log.warning("bridge not stopped: %s", error)


def create_root():
    """Create the window with the class that ai-hive.desktop names.

    The class can only be given while the window is created. Tk has no
    `wm class` command, and tkinter has no `wm_class` method. Tk changes the
    name to title case itself, so StartupWMClass must say "Aihive" too.
    """
    return tk.Tk(className="Aihive")


def self_test():
    """Checks that only make sense on the person's own computer."""
    failures = 0

    def check(title, work):
        nonlocal failures
        try:
            print(f"[TAMAM] {title}: {work()}")
        except Exception as error:
            failures += 1
            print(f"[HATA]  {title}: {error}")

    def expect(condition, message):
        if not condition:
            raise RuntimeError(message)

    def window():
        root = create_root()
        try:
            app = HiveApp(root, manage_bridge=False)
            root.update()
            name = root.winfo_class()
            app.closing = True
            entry = (ROOT_DIR / "linux" / "ai-hive.desktop").read_text(encoding="utf-8")
            expect(f"StartupWMClass={name}\n" in entry, f"pencere sınıfı {name} menü kaydıyla uyuşmuyor")
            return f"Python {sys.version.split()[0]}, Tk {root.tk.call('info', 'patchlevel')}, sınıf {name}"
        finally:
            root.destroy()

    def single():
        first = lifecycle.listener_pid()
        expect(lifecycle.ensure() is False, "ikinci bir Bridge başlatıldı")
        expect(lifecycle.listener_pid() == first, "Bridge süreci değişti")
        return f"tek süreç, PID {first}"

    def restart():
        before = lifecycle.listener_pid()
        lifecycle.restart()
        after = lifecycle.listener_pid()
        expect(after and after != before, "süreç yenilenmedi")
        return f"PID {before} → {after}"

    def connector():
        folder, _ = extension.sync()
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        expect(manifest["version"] == VERSION, f"eklenti sürümü {manifest['version']}")
        return f"{manifest['version']}, {folder}"

    def status():
        data = api("/api/status")
        expect(data["version"] == VERSION, f"Bridge sürümü {data['version']}")
        return f"sürüm {data['version']}, {len(data['agents'])} AI oturumu"

    was_running = lifecycle.probe() is not None
    check("Pencere", window)
    check("Bridge başlatma", lambda: "başlatıldı" if lifecycle.ensure() else "zaten çalışıyordu")
    check("/api/status", status)
    check("İkinci Bridge engeli", single)
    check("Bridge yeniden başlatma", restart)
    check("Firefox eklentisi", connector)
    if not was_running:
        check("Bridge durdurma", lambda: "durduruldu" if lifecycle.stop() else "kapalıydı")
    print("Sonuç: " + ("bütün testler geçti" if not failures else f"{failures} test başarısız"))
    return 1 if failures else 0


def main(arguments):
    if arguments == ["--version"]:
        print(VERSION)
        return 0
    handler = logging.handlers.RotatingFileHandler(cache_dir() / "app.log", maxBytes=500_000, backupCount=1,
                                                   encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler], format="%(asctime)s %(levelname)s %(message)s")
    try:
        if arguments == ["--test"]:
            return self_test()
        if arguments:
            print("Kullanım: ai-hive [--test | --version | start | stop | restart | status | update | uninstall]",
                  file=sys.stderr)
            return 2
        with open(runtime_dir() / "ai-hive-app.lock", "w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                with contextlib.suppress(OSError, RuntimeError, ValueError):
                    api("/api/ui/raise", {})
                print("AI HIVE zaten açık; pencere öne getirildi.")
                return 0
            root = create_root()

            def crashed(kind, error, trace):
                log.error("interface error", exc_info=(kind, error, trace))
                app.notify(f"Beklenmeyen arayüz hatası. Ayrıntı: {cache_dir() / 'app.log'}", RED)
            app = HiveApp(root)
            root.report_callback_exception = crashed
            for number in (signal.SIGTERM, signal.SIGINT):
                # Closed from the event loop, never in the middle of drawing.
                signal.signal(number, lambda *_args: app.results.put((lambda _value: app.close(), None)))
            log.info("AI HIVE %s started (Tk %s)", VERSION, root.tk.call("info", "patchlevel"))
            root.mainloop()
            app.finish()
    except tk.TclError as error:
        log.error("window could not be created: %s", error)
        print(f"AI HIVE penceresi açılamadı: {error}\nLog: {cache_dir() / 'app.log'}", file=sys.stderr)
        return 1
    if app.restart_after_close:
        os.chdir(Path.home())
        os.execv(sys.executable, [sys.executable, str(install_dir() / "desktop.py")])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
