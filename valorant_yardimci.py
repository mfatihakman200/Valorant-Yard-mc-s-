"""
Valorant Yan Panel (Yardımcı) v2

Oyuna hiçbir şekilde bağlanmaz: ekran okumaz, bellek okumaz, oyun işlemine
dokunmaz, global klavye kancası kullanmaz. Tamamen elle kullanılan bir
yan paneldir; kısayol tuşları yalnızca bu pencere seçiliyken çalışır.

Özellikler
  - Maç takibi: skor, tur, taraf (Atak/Savunma, yarı zaman ve uzatma),
    tur geçmişi şeridi, kayıp serisi, geri al
  - Zamanlayıcılar: hazır ve özel geri sayımlar
  - Ekonomi: sonraki round kredi tahmini, alım önerisi, silah/kalkan sepeti
  - Takım: 5 oyuncunun kredisi, silah bırakma planı, ult puanı takibi
  - Notlar: genel, harita ve ajan bazında; otomatik kaydedilir
  - Geçmiş: maç kaydı, istatistikler, CSV dışa aktarma
  - Pencere konumu, saydamlık ve ayarlar hatırlanır

Kısayollar (pencere seçiliyken): F1 tur kazandık, F2 tur kaybettik, F3 geri al

Kullanım: python valorant_yardimci.py
Exe: pyinstaller --onefile --windowed valorant_yardimci.py
"""

import csv
import json
import os
import re
import sys
import time
import tkinter as tk
from datetime import datetime
from tkinter import ttk

# ---------------------------------------------------------------------------
# Oyun sabitleri: oyun güncellenirse değerleri buradan düzenleyin.
# ---------------------------------------------------------------------------
WIN_BONUS = 3000
LOSS_BONUS = (1900, 2400, 2900)  # 1., 2., 3+ üst üste kayıp
KILL_BONUS = 200
PLANT_BONUS = 300  # atak tarafı, spike kurulursa
MAX_CREDITS = 9000
START_CREDITS = 800  # 1. ve 13. round
OT_CREDITS = 5000  # uzatma roundları
ROUNDS_HALF = 12
ROUNDS_TO_WIN = 13

WEAPONS = {
    "Classic": 0, "Shorty": 300, "Frenzy": 450, "Ghost": 500, "Sheriff": 800,
    "Stinger": 1100, "Spectre": 1600, "Bucky": 850, "Judge": 1850,
    "Bulldog": 2050, "Guardian": 2250, "Phantom": 2900, "Vandal": 2900,
    "Marshal": 950, "Outlaw": 2400, "Operator": 4700, "Ares": 1600,
    "Odin": 3200,
}
LIGHT_SHIELD = 400
HEAVY_SHIELD = 1000
FULL_BUY = 2900 + HEAVY_SHIELD
RIFLE = 2900

DEFAULT_MAPS = ["Ascent", "Bind", "Haven", "Split", "Icebox", "Breeze",
                "Fracture", "Pearl", "Lotus", "Sunset", "Abyss"]
DEFAULT_AGENTS = [
    "Astra", "Breach", "Brimstone", "Chamber", "Clove", "Cypher", "Deadlock",
    "Fade", "Gekko", "Harbor", "Iso", "Jett", "KAY/O", "Killjoy", "Neon",
    "Omen", "Phoenix", "Raze", "Reyna", "Sage", "Skye", "Sova", "Tejo",
    "Viper", "Vyse", "Waylay", "Yoru",
]

# ---------------------------------------------------------------------------
# Renkler ve yazı tipleri
# ---------------------------------------------------------------------------
BG = "#1b1d23"
PANEL = "#262932"
HOVER = "#3a3e4a"
FG = "#e6e6e6"
MUTED = "#8a8f9c"
ACCENT = "#ff4655"
GOOD = "#4cd08a"
DEFENSE = "#4cc9f0"
FONT = ("Segoe UI", 9)
FONT_B = ("Segoe UI", 9, "bold")
MONO = ("Consolas", 13, "bold")
MONO_BIG = ("Consolas", 22, "bold")


# ===========================================================================
# Saf mantık (arayüzden bağımsız, test edilebilir)
# ===========================================================================
def loss_bonus(streak):
    """Üst üste `streak` kayıptan sonra alınan kayıp bonusu."""
    if streak <= 0:
        return 0
    return LOSS_BONUS[min(streak, len(LOSS_BONUS)) - 1]


def project_credits(current, won, loss_streak_before, kills=0, planted=False):
    """Bir round sonunda tahmini kredi."""
    gain = WIN_BONUS if won else loss_bonus(loss_streak_before + 1)
    gain += KILL_BONUS * max(0, kills)
    if planted:
        gain += PLANT_BONUS
    return min(MAX_CREDITS, current + gain)


def buy_advice(credits):
    if credits >= FULL_BUY:
        return "Full buy: tüfek + ağır kalkan + yetenekler"
    if credits >= RIFLE + LIGHT_SHIELD:
        return "Tüfek + hafif kalkan"
    if credits >= RIFLE:
        return "Tüfek (kalkansız) ya da Spectre + ağır kalkan"
    if credits >= 2000:
        return "Half buy: Spectre/Bulldog/Marshal + hafif kalkan"
    if credits >= 1000:
        return "Force: Sheriff/Ghost/Bucky + hafif kalkan"
    return "Eco: tasarruf et (Classic + yetenek)"


def drop_plan(players):
    """players: [(ad, kredi)]. Tüfek bırakabilecek ve alamayacak oyuncuları eşler."""
    donors = sorted([p for p in players if p[1] >= FULL_BUY + RIFLE],
                    key=lambda p: -p[1])
    receivers = sorted([p for p in players if p[1] < RIFLE],
                       key=lambda p: p[1])
    lines = []
    for donor, receiver in zip(donors, receivers):
        lines.append(f"{donor[0]} ({donor[1]}) → {receiver[0]} ({receiver[1]}) "
                     f"tüfek bırakabilir")
    return lines


def opposite(side):
    return "Savunma" if side == "Atak" else "Atak"


class MatchState:
    """Tur geçmişinden skor, taraf ve kayıp serisini hesaplar."""

    def __init__(self):
        self.history = []  # "W" / "L"
        self.start_side = "Atak"
        self.flip = False
        self.listeners = []

    # -- hesaplananlar ------------------------------------------------------
    @property
    def ours(self):
        return self.history.count("W")

    @property
    def theirs(self):
        return self.history.count("L")

    @property
    def round_no(self):
        return len(self.history) + 1

    def finished(self):
        hi, lo = max(self.ours, self.theirs), min(self.ours, self.theirs)
        return hi >= ROUNDS_TO_WIN and hi - lo >= 2

    def winner(self):
        if not self.finished():
            return None
        return "W" if self.ours > self.theirs else "L"

    def in_overtime(self):
        return len(self.history) >= ROUNDS_HALF * 2

    def side(self):
        idx = len(self.history)
        if idx < ROUNDS_HALF:
            s = self.start_side
        elif idx < ROUNDS_HALF * 2:
            s = opposite(self.start_side)
        else:
            s = self.start_side if (idx - ROUNDS_HALF * 2) % 2 == 0 \
                else opposite(self.start_side)
        return opposite(s) if self.flip else s

    def loss_streak(self):
        idx = len(self.history)
        if idx >= ROUNDS_HALF * 2:
            return 0
        base = ROUNDS_HALF if idx >= ROUNDS_HALF else 0
        streak = 0
        for i in range(idx - 1, base - 1, -1):
            if self.history[i] == "L":
                streak += 1
            else:
                break
        return streak

    def start_credits(self):
        idx = len(self.history)
        if idx in (0, ROUNDS_HALF):
            return START_CREDITS
        if idx >= ROUNDS_HALF * 2:
            return OT_CREDITS
        return None

    # -- işlemler -------------------------------------------------------------
    def add(self, result):
        if self.finished():
            return False
        self.history.append(result)
        self._notify()
        return True

    def undo(self):
        if self.history:
            self.history.pop()
            self._notify()

    def reset(self):
        self.history.clear()
        self.flip = False
        self._notify()

    def set_start_side(self, side):
        self.start_side = side
        self._notify()

    def toggle_flip(self):
        self.flip = not self.flip
        self._notify()

    def _notify(self):
        for fn in self.listeners:
            fn()


def compute_stats(matches):
    n = len(matches)
    if n == 0:
        return {"n": 0}
    wins = sum(1 for m in matches if m["bizim"] > m["rakip"])
    k = sum(m["k"] for m in matches)
    d = sum(m["d"] for m in matches)
    a = sum(m["a"] for m in matches)
    agents, maps = {}, {}
    for m in matches:
        agents[m["ajan"]] = agents.get(m["ajan"], 0) + 1
        w, t = maps.get(m["harita"], (0, 0))
        maps[m["harita"]] = (w + (m["bizim"] > m["rakip"]), t + 1)
    best_agent = max(agents, key=agents.get) if agents else "-"
    eligible = {k_: v for k_, v in maps.items() if v[1] >= 2}
    best_map = "-"
    if eligible:
        best_map = max(eligible, key=lambda x: eligible[x][0] / eligible[x][1])
    return {
        "n": n, "wins": wins, "winrate": 100.0 * wins / n,
        "avg_k": k / n, "avg_d": d / n, "avg_a": a / n,
        "kd": k / d if d else float(k),
        "best_agent": best_agent, "best_map": best_map,
    }


def parse_int(text, default=None):
    try:
        return int(str(text).replace(".", "").replace(",", "").strip())
    except ValueError:
        return default


# ===========================================================================
# Kalıcı veri
# ===========================================================================
def data_dir():
    base = os.environ.get("APPDATA") or os.path.join(
        os.path.expanduser("~"), ".config")
    path = os.path.join(base, "ValorantYardimci")
    try:
        os.makedirs(path, exist_ok=True)
        return path
    except OSError:
        if getattr(sys, "frozen", False):
            return os.path.dirname(sys.executable)
        return os.path.dirname(os.path.abspath(__file__))


class Store:
    def __init__(self, path):
        self.path = path
        self.data = {}
        self.root = None
        self._pending = None
        try:
            with open(path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                self.data = loaded
        except (OSError, ValueError):
            pass

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        self.touch()

    def touch(self):
        if self.root is None:
            self.save()
        elif self._pending is None:
            self._pending = self.root.after(500, self.save)

    def save(self):
        if self._pending is not None and self.root is not None:
            try:
                self.root.after_cancel(self._pending)
            except tk.TclError:
                pass
        self._pending = None
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def maps(self):
        return list(self.data.get("maps", DEFAULT_MAPS))

    def agents(self):
        return list(self.data.get("agents", DEFAULT_AGENTS))


# ===========================================================================
# Arayüz yardımcıları
# ===========================================================================
def setup_style(root):
    st = ttk.Style(root)
    st.theme_use("clam")
    st.configure(".", background=BG, foreground=FG, fieldbackground=PANEL,
                 font=FONT, borderwidth=0)
    st.configure("TNotebook", background=BG, borderwidth=0)
    st.configure("TNotebook.Tab", background=PANEL, foreground=MUTED,
                 padding=(9, 4), font=FONT)
    st.map("TNotebook.Tab",
           background=[("selected", ACCENT)],
           foreground=[("selected", "#ffffff")])
    st.configure("TCombobox", fieldbackground=PANEL, background=HOVER,
                 foreground=FG, arrowcolor=FG, bordercolor=PANEL)
    st.map("TCombobox",
           fieldbackground=[("readonly", PANEL)],
           foreground=[("readonly", FG)],
           selectbackground=[("readonly", PANEL)],
           selectforeground=[("readonly", FG)])
    st.configure("Treeview", background=PANEL, fieldbackground=PANEL,
                 foreground=FG, rowheight=22, font=FONT)
    st.configure("Treeview.Heading", background=HOVER, foreground=FG,
                 font=FONT_B)
    st.map("Treeview", background=[("selected", ACCENT)],
           foreground=[("selected", "#ffffff")])
    root.option_add("*TCombobox*Listbox.background", PANEL)
    root.option_add("*TCombobox*Listbox.foreground", FG)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)


def flat_button(parent, text, command, width=None, bg=HOVER):
    kwargs = dict(text=text, command=command, bg=bg, fg=FG, relief="flat",
                  activebackground=ACCENT, activeforeground="#ffffff", font=FONT,
                  cursor="hand2", highlightthickness=0, bd=0, padx=6, pady=2)
    if width:
        kwargs["width"] = width
    return tk.Button(parent, **kwargs)


def make_entry(parent, width, value=""):
    e = tk.Entry(parent, width=width, bg=BG, fg=FG, insertbackground=FG,
                 relief="flat", font=FONT, highlightthickness=0)
    if value != "":
        e.insert(0, str(value))
    return e


def label(parent, text, fg=FG, bg=PANEL, font=FONT, **kw):
    return tk.Label(parent, text=text, bg=bg, fg=fg, font=font, **kw)


def section(parent, title):
    tk.Label(parent, text=title, anchor="w", bg=BG, fg=MUTED,
             font=FONT).pack(fill="x", padx=10, pady=(8, 0))


# ===========================================================================
# Zamanlayıcılar
# ===========================================================================
class CountdownTimer:
    """Elle başlatılan geri sayım; zaman monotonic saatle hesaplanır."""

    def __init__(self, parent, root, name, seconds, on_remove, sound):
        self.root = root
        self.total = seconds
        self.remaining = float(seconds)
        self.end_time = None
        self.job = None
        self.sound = sound

        self.frame = tk.Frame(parent, bg=PANEL)
        self.frame.pack(fill="x", padx=8, pady=3)
        label(self.frame, name, width=10, anchor="w").pack(
            side="left", padx=(6, 0))
        self.value = tk.Label(self.frame, text=self._fmt(), width=6,
                              bg=PANEL, fg=ACCENT, font=MONO)
        self.value.pack(side="left")
        flat_button(self.frame, "Başlat/Durdur", self.toggle).pack(
            side="left", padx=2)
        flat_button(self.frame, "↺", self.reset, width=2).pack(side="left")
        flat_button(self.frame, "×", lambda: on_remove(self), width=2).pack(
            side="left")

    def _fmt(self):
        secs = max(0, int(round(self.remaining)))
        m, s = divmod(secs, 60)
        return f"{m:02d}:{s:02d}"

    def toggle(self):
        self.stop() if self.end_time is not None else self.start()

    def start(self):
        if self.remaining <= 0:
            self.remaining = float(self.total)
        self.end_time = time.monotonic() + self.remaining
        self._tick()

    def stop(self):
        if self.end_time is not None:
            self.remaining = max(0.0, self.end_time - time.monotonic())
        self.end_time = None
        if self.job is not None:
            self.root.after_cancel(self.job)
            self.job = None
        self.value.config(text=self._fmt())

    def reset(self):
        self.stop()
        self.remaining = float(self.total)
        self.value.config(text=self._fmt())

    def destroy(self):
        self.stop()
        self.frame.destroy()

    def _tick(self):
        if self.end_time is None:
            return
        self.remaining = max(0.0, self.end_time - time.monotonic())
        self.value.config(text=self._fmt())
        if self.remaining <= 0:
            self.end_time = None
            self.job = None
            if self.sound():
                self.root.bell()
            self._flash(8)
            return
        self.job = self.root.after(200, self._tick)

    def _flash(self, times):
        if times <= 0:
            self.value.config(bg=PANEL)
            return
        self.value.config(bg=ACCENT if times % 2 == 0 else PANEL)
        self.root.after(350, lambda: self._flash(times - 1))


class TimerTab:
    PRESETS = [("Buy phase", 30), ("Round", 100), ("Spike", 45),
               ("Ult/yetenek", 45)]

    def __init__(self, parent, root, store):
        self.root = root
        self.store = store
        self.timers = []
        self.sound_var = tk.BooleanVar(value=store.get("sound", True))

        top = tk.Frame(parent, bg=BG)
        top.pack(fill="x", padx=8, pady=(6, 0))
        tk.Checkbutton(top, text="Sesli uyarı", variable=self.sound_var,
                       command=lambda: store.set("sound", self.sound_var.get()),
                       bg=BG, fg=FG, selectcolor=PANEL, activebackground=BG,
                       activeforeground=FG, font=FONT).pack(side="left")
        flat_button(top, "Hepsini sıfırla", self.reset_all).pack(side="right")

        self.container = tk.Frame(parent, bg=BG)
        self.container.pack(fill="x")
        for name, secs in self.PRESETS:
            self._add(name, secs)

        add = tk.Frame(parent, bg=BG)
        add.pack(fill="x", padx=8, pady=(4, 0))
        self.name_entry = make_entry(add, 10, "Özel")
        self.name_entry.pack(side="left", padx=(6, 2))
        self.sec_entry = make_entry(add, 5, "60")
        self.sec_entry.pack(side="left", padx=2)
        tk.Label(add, text="sn", bg=BG, fg=MUTED, font=FONT).pack(side="left")
        flat_button(add, "Ekle", self.add_custom).pack(side="left", padx=4)

    def _add(self, name, secs):
        self.timers.append(CountdownTimer(
            self.container, self.root, name, secs, self._remove,
            self.sound_var.get))

    def add_custom(self):
        secs = parse_int(self.sec_entry.get())
        if not secs or secs <= 0:
            return
        self._add(self.name_entry.get().strip()[:10] or "Özel", secs)

    def _remove(self, timer):
        timer.destroy()
        self.timers.remove(timer)

    def reset_all(self):
        for t in self.timers:
            t.reset()


# ===========================================================================
# Skor şeridi (her zaman görünür)
# ===========================================================================
class ScoreBar:
    def __init__(self, parent, match):
        self.match = match
        frame = tk.Frame(parent, bg=PANEL)
        frame.pack(fill="x", padx=8, pady=(4, 2))

        top = tk.Frame(frame, bg=PANEL)
        top.pack(fill="x", padx=8, pady=(6, 0))
        self.score_label = tk.Label(top, bg=PANEL, fg=FG, font=MONO_BIG)
        self.score_label.pack(side="left")
        self.side_label = tk.Label(top, bg=PANEL, font=("Segoe UI", 12, "bold"))
        self.side_label.pack(side="right")

        self.info_label = label(frame, "", fg=MUTED)
        self.info_label.pack(anchor="w", padx=8)
        self.status_label = label(frame, "", fg=GOOD, font=FONT_B)
        self.status_label.pack(anchor="w", padx=8)

        self.chips = tk.Frame(frame, bg=PANEL)
        self.chips.pack(anchor="w", padx=8, pady=2)

        row = tk.Frame(frame, bg=PANEL)
        row.pack(fill="x", padx=6, pady=(2, 2))
        flat_button(row, "Kazandık F1", lambda: match.add("W"),
                    bg=HOVER).pack(side="left", padx=2)
        flat_button(row, "Kaybettik F2", lambda: match.add("L"),
                    bg=HOVER).pack(side="left", padx=2)
        flat_button(row, "Geri al F3", match.undo).pack(side="left", padx=2)
        flat_button(row, "Sıfırla", match.reset).pack(side="left", padx=2)

        row2 = tk.Frame(frame, bg=PANEL)
        row2.pack(fill="x", padx=8, pady=(0, 6))
        label(row2, "İlk taraf:").pack(side="left")
        self.side_var = tk.StringVar(value=match.start_side)
        cb = ttk.Combobox(row2, textvariable=self.side_var, state="readonly",
                          values=("Atak", "Savunma"), width=8)
        cb.pack(side="left", padx=4)
        cb.bind("<<ComboboxSelected>>",
                lambda _e: match.set_start_side(self.side_var.get()))
        flat_button(row2, "Tarafı ters çevir", match.toggle_flip).pack(
            side="left", padx=4)

        match.listeners.append(self.refresh)
        self.refresh()

    def refresh(self):
        m = self.match
        self.score_label.config(text=f"{m.ours} - {m.theirs}")
        side = m.side()
        self.side_label.config(text=side.upper(),
                               fg=ACCENT if side == "Atak" else DEFENSE)
        parts = [f"Tur {m.round_no}", f"Kayıp serisi: {m.loss_streak()}"]
        sc = m.start_credits()
        if sc is not None:
            parts.append(f"Başlangıç kredisi: {sc}")
        self.info_label.config(text="  •  ".join(parts))
        if m.finished():
            self.status_label.config(
                text="MAÇ BİTTİ: " + ("KAZANDIK" if m.winner() == "W"
                                      else "KAYBETTİK"),
                fg=GOOD if m.winner() == "W" else ACCENT)
        elif m.in_overtime():
            self.status_label.config(text="UZATMA", fg=ACCENT)
        elif m.round_no == ROUNDS_HALF + 1:
            self.status_label.config(text="Yarı zaman: taraf değişti", fg=MUTED)
        else:
            self.status_label.config(text="")
        for w in self.chips.winfo_children():
            w.destroy()
        for i, r in enumerate(m.history):
            tk.Label(self.chips, text=r, width=2, font=("Consolas", 8, "bold"),
                     bg=GOOD if r == "W" else ACCENT, fg="#101010").grid(
                row=i // 15, column=i % 15, padx=1, pady=1)


# ===========================================================================
# Ekonomi sekmesi
# ===========================================================================
class EconomyTab:
    def __init__(self, parent, match):
        self.match = match
        self.cart = []  # (ad, fiyat)

        box = tk.Frame(parent, bg=PANEL)
        box.pack(fill="x", padx=8, pady=(6, 3))
        row = tk.Frame(box, bg=PANEL)
        row.pack(fill="x", padx=8, pady=(6, 2))
        label(row, "Kredim:").pack(side="left")
        self.credit_var = tk.StringVar(value="0")
        self.credit_entry = tk.Entry(
            row, textvariable=self.credit_var, width=7, bg=BG, fg=ACCENT,
            insertbackground=FG, relief="flat", font=MONO)
        self.credit_entry.pack(side="left", padx=6)
        self.advice_label = label(box, "", fg=GOOD, wraplength=340,
                                  justify="left", anchor="w")
        self.advice_label.pack(anchor="w", padx=8, pady=(0, 6))

        proj = tk.Frame(parent, bg=PANEL)
        proj.pack(fill="x", padx=8, pady=3)
        label(proj, "Sonraki round tahmini", fg=MUTED).pack(
            anchor="w", padx=8, pady=(4, 0))
        r1 = tk.Frame(proj, bg=PANEL)
        r1.pack(fill="x", padx=8)
        self.result_var = tk.StringVar(value="W")
        for text, val in (("Kazan", "W"), ("Kaybet", "L")):
            tk.Radiobutton(r1, text=text, variable=self.result_var, value=val,
                           command=self.refresh, bg=PANEL, fg=FG,
                           selectcolor=BG, activebackground=PANEL,
                           activeforeground=FG, font=FONT).pack(side="left")
        label(r1, "Kill:").pack(side="left", padx=(8, 2))
        self.kills = tk.Spinbox(r1, from_=0, to=5, width=3, bg=BG, fg=FG,
                                relief="flat", font=FONT,
                                command=self.refresh,
                                buttonbackground=HOVER)
        self.kills.pack(side="left")
        self.kills.bind("<KeyRelease>", lambda _e: self.refresh())
        self.plant_var = tk.BooleanVar(value=False)
        tk.Checkbutton(r1, text="Spike kuruldu", variable=self.plant_var,
                       command=self.refresh, bg=PANEL, fg=FG, selectcolor=BG,
                       activebackground=PANEL, activeforeground=FG,
                       font=FONT).pack(side="left", padx=6)
        self.proj_label = label(proj, "", fg=ACCENT, font=FONT_B)
        self.proj_label.pack(anchor="w", padx=8, pady=(2, 6))

        cart = tk.Frame(parent, bg=PANEL)
        cart.pack(fill="both", expand=True, padx=8, pady=3)
        label(cart, "Alışveriş sepeti", fg=MUTED).pack(
            anchor="w", padx=8, pady=(4, 0))
        r2 = tk.Frame(cart, bg=PANEL)
        r2.pack(fill="x", padx=8, pady=2)
        self.weapon_var = tk.StringVar()
        self.weapon_cb = ttk.Combobox(
            r2, textvariable=self.weapon_var, state="readonly", width=16,
            values=[f"{n} ({p})" for n, p in WEAPONS.items()])
        self.weapon_cb.current(list(WEAPONS).index("Vandal"))
        self.weapon_cb.pack(side="left")
        flat_button(r2, "Silah ekle", self.add_weapon).pack(side="left", padx=3)
        r3 = tk.Frame(cart, bg=PANEL)
        r3.pack(fill="x", padx=8, pady=2)
        flat_button(r3, f"Hafif +{LIGHT_SHIELD}",
                    lambda: self._add("Hafif kalkan", LIGHT_SHIELD)).pack(
            side="left", padx=1)
        flat_button(r3, f"Ağır +{HEAVY_SHIELD}",
                    lambda: self._add("Ağır kalkan", HEAVY_SHIELD)).pack(
            side="left", padx=1)
        label(r3, "Yetenek:").pack(side="left", padx=(6, 0))
        self.extra_entry = make_entry(r3, 5, "0")
        self.extra_entry.pack(side="left", padx=3)
        flat_button(r3, "Ekle", self.add_extra).pack(side="left")

        self.listbox = tk.Listbox(cart, height=5, bg=BG, fg=FG, relief="flat",
                                  selectbackground=ACCENT, font=FONT,
                                  highlightthickness=0, activestyle="none")
        self.listbox.pack(fill="x", padx=8, pady=3)
        self.total_label = label(cart, "", font=FONT_B)
        self.total_label.pack(anchor="w", padx=8)
        r4 = tk.Frame(cart, bg=PANEL)
        r4.pack(fill="x", padx=8, pady=(2, 6))
        flat_button(r4, "Seçileni sil", self.remove_selected).pack(
            side="left", padx=2)
        flat_button(r4, "Temizle", self.clear_cart).pack(side="left", padx=2)
        flat_button(r4, "Sepeti krediden düş", self.spend_cart).pack(
            side="left", padx=2)

        self.credit_var.trace_add("write", lambda *_a: self.refresh())
        match.listeners.append(self.refresh)
        self.refresh()

    # -- sepet ----------------------------------------------------------------
    def credits(self):
        return max(0, parse_int(self.credit_var.get(), 0) or 0)

    def _add(self, name, price):
        self.cart.append((name, price))
        self.refresh()

    def add_weapon(self):
        name = self.weapon_var.get().rsplit(" (", 1)[0]
        if name in WEAPONS:
            self._add(name, WEAPONS[name])

    def add_extra(self):
        price = parse_int(self.extra_entry.get(), 0)
        if price and price > 0:
            self._add("Yetenek/diğer", price)

    def remove_selected(self):
        sel = self.listbox.curselection()
        if sel:
            del self.cart[sel[0]]
            self.refresh()

    def clear_cart(self):
        self.cart.clear()
        self.refresh()

    def spend_cart(self):
        total = sum(p for _n, p in self.cart)
        self.credit_var.set(str(max(0, self.credits() - total)))
        self.cart.clear()
        self.refresh()

    # -- gösterim -------------------------------------------------------------
    def refresh(self):
        credits = self.credits()
        self.advice_label.config(text="Öneri: " + buy_advice(credits))

        won = self.result_var.get() == "W"
        kills = max(0, min(5, parse_int(self.kills.get(), 0) or 0))
        streak = self.match.loss_streak()
        nxt = project_credits(credits, won, streak, kills,
                              self.plant_var.get())
        gain = nxt - credits
        self.proj_label.config(
            text=f"Tahmini kredi: {nxt}  ({gain:+d}, mevcut kayıp serisi: {streak})")

        self.listbox.delete(0, "end")
        for name, price in self.cart:
            self.listbox.insert("end", f"{name:<16}{price:>6}")
        total = sum(p for _n, p in self.cart)
        remaining = credits - total
        self.total_label.config(
            text=f"Toplam: {total}   Kalan: {remaining}",
            fg=GOOD if remaining >= 0 else ACCENT)


# ===========================================================================
# Takım sekmesi: kredi ve ult takibi
# ===========================================================================
class TeamTab:
    def __init__(self, parent, store):
        self.store = store
        saved = store.get("team") or []
        self.rows = []

        head = tk.Frame(parent, bg=BG)
        head.pack(fill="x", padx=8, pady=(6, 0))
        for text, w in (("Oyuncu", 9), ("Kredi", 6), ("Ult", 4), ("Puan", 6)):
            tk.Label(head, text=text, width=w, bg=BG, fg=MUTED,
                     font=FONT, anchor="w").pack(side="left", padx=2)

        self.container = tk.Frame(parent, bg=BG)
        self.container.pack(fill="x")
        for i in range(5):
            s = saved[i] if i < len(saved) and isinstance(saved[i], dict) else {}
            self._add_row(i, s)

        self.summary = label(parent, "", bg=BG, wraplength=350, justify="left",
                             anchor="w")
        self.summary.pack(fill="x", padx=10, pady=(8, 0))
        r = tk.Frame(parent, bg=BG)
        r.pack(fill="x", padx=8, pady=6)
        flat_button(r, "Tüm ultlara +1", self.all_plus).pack(
            side="left", padx=2)
        flat_button(r, "Kredileri sıfırla", self.clear_credits).pack(
            side="left", padx=2)
        self.refresh()

    def _add_row(self, i, s):
        frame = tk.Frame(self.container, bg=PANEL)
        frame.pack(fill="x", padx=8, pady=2)
        name = make_entry(frame, 9, s.get("name", "Ben" if i == 0
                                          else f"Oyuncu {i + 1}"))
        name.pack(side="left", padx=2, pady=3)
        credit = make_entry(frame, 6, s.get("credits", 0))
        credit.pack(side="left", padx=2)
        req = tk.Spinbox(frame, from_=1, to=12, width=3, bg=BG, fg=FG,
                         relief="flat", font=FONT, buttonbackground=HOVER,
                         command=self.refresh)
        req.delete(0, "end")
        req.insert(0, str(s.get("req", 7)))
        req.pack(side="left", padx=2)
        pts = label(frame, "", font=FONT_B, width=5)
        pts.pack(side="left", padx=2)
        row = {"name": name, "credit": credit, "req": req, "pts_label": pts,
               "pts": int(s.get("pts", 0)) if str(s.get("pts", 0)).isdigit()
               else 0}
        flat_button(frame, "+", lambda r=row: self._bump(r, 1), width=2).pack(
            side="left")
        flat_button(frame, "−", lambda r=row: self._bump(r, -1), width=2).pack(
            side="left")
        flat_button(frame, "✓", lambda r=row: self._used(r), width=2).pack(
            side="left")
        for w in (name, credit, req):
            w.bind("<KeyRelease>", lambda _e: self.refresh())
        self.rows.append(row)

    def _req(self, row):
        return max(1, parse_int(row["req"].get(), 7) or 7)

    def _bump(self, row, delta):
        row["pts"] = max(0, row["pts"] + delta)
        self.refresh()

    def _used(self, row):
        row["pts"] = 0
        self.refresh()

    def all_plus(self):
        for r in self.rows:
            r["pts"] += 1
        self.refresh()

    def clear_credits(self):
        for r in self.rows:
            r["credit"].delete(0, "end")
            r["credit"].insert(0, "0")
        self.refresh()

    def refresh(self):
        players = []
        for r in self.rows:
            need = self._req(r)
            ready = r["pts"] >= need
            r["pts_label"].config(text=f"{r['pts']}/{need}",
                                  fg=GOOD if ready else FG)
            players.append((r["name"].get().strip() or "?",
                            max(0, parse_int(r["credit"].get(), 0) or 0)))
        total = sum(c for _n, c in players)
        full = sum(1 for _n, c in players if c >= FULL_BUY)
        ults = [n for (n, _c), r in zip(players, self.rows)
                if r["pts"] >= self._req(r)]
        lines = [f"Takım kredisi: {total}  •  Full buy yapabilen: {full}/5"]
        lines += drop_plan(players)
        if ults:
            lines.append("Ult hazır: " + ", ".join(ults))
        self.summary.config(text="\n".join(lines))
        self.store.set("team", [
            {"name": r["name"].get(), "credits": r["credit"].get(),
             "req": r["req"].get(), "pts": r["pts"]} for r in self.rows])


# ===========================================================================
# Notlar sekmesi: genel / harita / ajan
# ===========================================================================
class NotesTab:
    KINDS = ("Genel", "Harita", "Ajan")

    def __init__(self, parent, root, store):
        self.root = root
        self.store = store
        self.current_key = None

        top = tk.Frame(parent, bg=BG)
        top.pack(fill="x", padx=8, pady=(6, 2))
        self.kind_var = tk.StringVar(value="Genel")
        self.kind_cb = ttk.Combobox(top, textvariable=self.kind_var,
                                    state="readonly", values=self.KINDS,
                                    width=8)
        self.kind_cb.pack(side="left")
        self.kind_cb.bind("<<ComboboxSelected>>", self._on_kind)
        self.item_var = tk.StringVar(value="Genel")
        self.item_cb = ttk.Combobox(top, textvariable=self.item_var, width=16)
        self.item_cb.pack(side="left", padx=4)
        self.item_cb.bind("<<ComboboxSelected>>", lambda _e: self._load())
        self.item_cb.bind("<Return>", lambda _e: self.add_item())
        self.add_btn = flat_button(top, "Ekle", self.add_item)
        self.add_btn.pack(side="left")

        frame = tk.Frame(parent, bg=PANEL)
        frame.pack(fill="both", expand=True, padx=8, pady=3)
        self.text = tk.Text(frame, wrap="word", bg=BG, fg=FG,
                            insertbackground=FG, relief="flat", font=FONT,
                            padx=6, pady=6, undo=True)
        self.text.pack(fill="both", expand=True, padx=6, pady=6)
        self.text.bind("<KeyRelease>", lambda _e: self._flush())
        self.text.bind("<FocusOut>", lambda _e: self._flush())

        self._legacy_import()
        self._refill()
        self._load()

    def _legacy_import(self):
        if self.store.get("notes"):
            return
        legacy = os.path.join(
            os.path.dirname(sys.executable) if getattr(sys, "frozen", False)
            else os.path.dirname(os.path.abspath(__file__)), "notlar.txt")
        if os.path.exists(legacy):
            try:
                with open(legacy, "r", encoding="utf-8") as f:
                    txt = f.read()
                if txt.strip():
                    self.store.set("notes", {"Genel::Genel": txt})
            except OSError:
                pass

    def _items(self):
        kind = self.kind_var.get()
        if kind == "Harita":
            return self.store.maps()
        if kind == "Ajan":
            return self.store.agents()
        return ["Genel"]

    def _refill(self):
        items = self._items()
        self.item_cb.config(values=items)
        if self.item_var.get() not in items:
            self.item_var.set(items[0])
        general = self.kind_var.get() == "Genel"
        self.item_cb.config(state="disabled" if general else "normal")
        self.add_btn.config(state="disabled" if general else "normal")

    def _key(self):
        return f"{self.kind_var.get()}::{self.item_var.get()}"

    def _on_kind(self, _e=None):
        self._flush()
        self.item_var.set("")
        self._refill()
        self._load()

    def _flush(self):
        if not self.current_key:
            return
        notes = self.store.get("notes") or {}
        txt = self.text.get("1.0", "end-1c")
        if txt.strip():
            notes[self.current_key] = txt
        else:
            notes.pop(self.current_key, None)
        self.store.set("notes", notes)

    def _load(self):
        self._flush()
        self.current_key = self._key()
        notes = self.store.get("notes") or {}
        self.text.delete("1.0", "end")
        self.text.insert("1.0", notes.get(self.current_key, ""))
        self.text.edit_reset()

    def add_item(self):
        name = self.item_var.get().strip()
        kind = self.kind_var.get()
        if not name or kind == "Genel":
            return
        key = "maps" if kind == "Harita" else "agents"
        items = self._items()
        if name not in items:
            items.append(name)
            self.store.set(key, items)
        self._refill()
        self._load()

    def flush(self):
        self._flush()


# ===========================================================================
# Geçmiş sekmesi: maç kaydı ve istatistik
# ===========================================================================
class HistoryTab:
    COLS = (("tarih", "Tarih", 50), ("harita", "Harita", 62),
            ("ajan", "Ajan", 62), ("skor", "Skor", 46),
            ("kda", "K/D/A", 62), ("sonuc", "Sonuç", 50))

    def __init__(self, parent, store, match, data_path):
        self.store = store
        self.match = match
        self.export_path = os.path.join(data_path, "mac_gecmisi.csv")
        self.matches = [m for m in (store.get("matches") or [])
                        if self._valid(m)]

        form = tk.Frame(parent, bg=PANEL)
        form.pack(fill="x", padx=8, pady=(6, 3))
        r1 = tk.Frame(form, bg=PANEL)
        r1.pack(fill="x", padx=6, pady=(6, 2))
        self.map_var = tk.StringVar()
        self.agent_var = tk.StringVar()
        self.map_cb = ttk.Combobox(r1, textvariable=self.map_var, width=10)
        self.map_cb.pack(side="left", padx=2)
        self.agent_cb = ttk.Combobox(r1, textvariable=self.agent_var, width=10)
        self.agent_cb.pack(side="left", padx=2)
        r2 = tk.Frame(form, bg=PANEL)
        r2.pack(fill="x", padx=6, pady=2)
        label(r2, "Skor").pack(side="left")
        self.our_e = make_entry(r2, 3, "0")
        self.our_e.pack(side="left", padx=2)
        label(r2, "-").pack(side="left")
        self.their_e = make_entry(r2, 3, "0")
        self.their_e.pack(side="left", padx=2)
        flat_button(r2, "Maçtan al", self.from_match).pack(side="left", padx=4)
        label(r2, "K/D/A").pack(side="left", padx=(6, 0))
        self.k_e = make_entry(r2, 3, "0")
        self.d_e = make_entry(r2, 3, "0")
        self.a_e = make_entry(r2, 3, "0")
        for e in (self.k_e, self.d_e, self.a_e):
            e.pack(side="left", padx=1)
        r3 = tk.Frame(form, bg=PANEL)
        r3.pack(fill="x", padx=6, pady=(2, 6))
        flat_button(r3, "Maçı kaydet", self.save_match, bg=HOVER).pack(
            side="left", padx=2)
        flat_button(r3, "Seçileni sil", self.delete_selected).pack(
            side="left", padx=2)
        flat_button(r3, "CSV'ye aktar", self.export_csv).pack(
            side="left", padx=2)

        self.tree = ttk.Treeview(parent, columns=[c[0] for c in self.COLS],
                                 show="headings", height=7)
        for key, title, width in self.COLS:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor="center")
        self.tree.pack(fill="x", padx=8, pady=3)

        self.stats_label = label(parent, "", bg=BG, justify="left",
                                 wraplength=350, anchor="w")
        self.stats_label.pack(fill="x", padx=10, pady=4)
        self.status_label = label(parent, "", fg=MUTED, bg=BG,
                                  wraplength=350, justify="left", anchor="w")
        self.status_label.pack(fill="x", padx=10)

        self.refresh_lists()
        self.render()

    @staticmethod
    def _valid(m):
        try:
            return all(isinstance(m[k], int) for k in
                       ("bizim", "rakip", "k", "d", "a")) and \
                all(isinstance(m[k], str) for k in ("tarih", "harita", "ajan"))
        except (KeyError, TypeError):
            return False

    def refresh_lists(self):
        self.map_cb.config(values=self.store.maps())
        self.agent_cb.config(values=self.store.agents())

    def from_match(self):
        for e, v in ((self.our_e, self.match.ours),
                     (self.their_e, self.match.theirs)):
            e.delete(0, "end")
            e.insert(0, str(v))

    def save_match(self):
        vals = [parse_int(e.get(), None) for e in
                (self.our_e, self.their_e, self.k_e, self.d_e, self.a_e)]
        if any(v is None or v < 0 for v in vals):
            self.status_label.config(text="Skor ve K/D/A sayı olmalı.",
                                     fg=ACCENT)
            return
        entry = {
            "tarih": datetime.now().strftime("%d.%m %H:%M"),
            "harita": self.map_var.get().strip() or "?",
            "ajan": self.agent_var.get().strip() or "?",
            "bizim": vals[0], "rakip": vals[1],
            "k": vals[2], "d": vals[3], "a": vals[4],
        }
        self.matches.append(entry)
        self.store.set("matches", self.matches)
        self.status_label.config(text="Maç kaydedildi.", fg=GOOD)
        self.render()

    def delete_selected(self):
        sel = self.tree.selection()
        if not sel:
            return
        idx = self.tree.index(sel[0])
        # Treeview en yeniden eskiye sıralı gösterilir.
        real = len(self.matches) - 1 - idx
        if 0 <= real < len(self.matches):
            del self.matches[real]
            self.store.set("matches", self.matches)
            self.render()

    def export_csv(self):
        try:
            with open(self.export_path, "w", newline="",
                      encoding="utf-8-sig") as f:
                w = csv.writer(f, delimiter=";")
                w.writerow(["Tarih", "Harita", "Ajan", "Bizim", "Rakip",
                            "K", "D", "A"])
                for m in self.matches:
                    w.writerow([m["tarih"], m["harita"], m["ajan"],
                                m["bizim"], m["rakip"], m["k"], m["d"],
                                m["a"]])
            self.status_label.config(text=f"Kaydedildi: {self.export_path}",
                                     fg=GOOD)
        except OSError as exc:
            self.status_label.config(text=f"Aktarılamadı: {exc}", fg=ACCENT)

    def render(self):
        self.tree.delete(*self.tree.get_children())
        for m in reversed(self.matches):
            res = ("Gal" if m["bizim"] > m["rakip"]
                   else "Mağ" if m["bizim"] < m["rakip"] else "Ber")
            self.tree.insert("", "end", values=(
                m["tarih"], m["harita"], m["ajan"],
                f"{m['bizim']}-{m['rakip']}", f"{m['k']}/{m['d']}/{m['a']}",
                res))
        s = compute_stats(self.matches)
        if s["n"] == 0:
            self.stats_label.config(text="Henüz kayıtlı maç yok.")
            return
        self.stats_label.config(text=(
            f"Maç: {s['n']}  •  Galibiyet: %{s['winrate']:.0f}\n"
            f"Ortalama K/D/A: {s['avg_k']:.1f} / {s['avg_d']:.1f} / "
            f"{s['avg_a']:.1f}  •  K/D: {s['kd']:.2f}\n"
            f"En çok oynanan ajan: {s['best_agent']}  •  "
            f"En iyi harita (≥2 maç): {s['best_map']}"))


# ===========================================================================
# Uygulama
# ===========================================================================
def restore_geometry(root, store, default):
    geo = store.get("geometry", default)
    m = re.fullmatch(r"(\d+)x(\d+)([+-]\d+)([+-]\d+)", str(geo))
    if not m:
        root.geometry(default)
        return
    w, h, x, y = int(m[1]), int(m[2]), int(m[3]), int(m[4])
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    if x < -w + 80 or y < 0 or x > sw - 80 or y > sh - 80:
        x, y = 40, 40
    w, h = max(340, min(w, sw)), max(500, min(h, sh))
    root.geometry(f"{w}x{h}+{x}+{y}")


def main():
    ddir = data_dir()
    store = Store(os.path.join(ddir, "ayarlar.json"))

    root = tk.Tk()
    store.root = root
    root.title("Valorant Yardımcı")
    root.configure(bg=BG)
    setup_style(root)
    restore_geometry(root, store, "420x800+40+40")

    match = MatchState()

    head = tk.Frame(root, bg=BG)
    head.pack(fill="x", padx=10, pady=(6, 0))
    tk.Label(head, text="VALORANT YARDIMCI", bg=BG, fg=ACCENT,
             font=("Segoe UI", 10, "bold")).pack(side="left")
    topmost = tk.BooleanVar(value=store.get("topmost", True))

    def apply_topmost():
        root.attributes("-topmost", topmost.get())
        store.set("topmost", topmost.get())

    tk.Checkbutton(head, text="Üstte", variable=topmost, command=apply_topmost,
                   bg=BG, fg=FG, selectcolor=PANEL, activebackground=BG,
                   activeforeground=FG, font=FONT).pack(side="right")

    def set_opacity(v):
        value = int(float(v))
        root.attributes("-alpha", value / 100)
        store.set("opacity", value)

    opacity = tk.Scale(root, from_=30, to=100, orient="horizontal",
                       showvalue=False, label="Saydamlık", bg=BG, fg=MUTED,
                       troughcolor=PANEL, highlightthickness=0, font=FONT,
                       command=set_opacity)
    opacity.set(store.get("opacity", 92))
    opacity.pack(fill="x", padx=12)
    root.attributes("-alpha", store.get("opacity", 92) / 100)
    apply_topmost()

    ScoreBar(root, match)

    nb = ttk.Notebook(root)
    nb.pack(fill="both", expand=True, padx=6, pady=(4, 6))
    tabs = {}
    for name in ("Zaman", "Ekonomi", "Takım", "Notlar", "Geçmiş"):
        f = tk.Frame(nb, bg=BG)
        nb.add(f, text=name)
        tabs[name] = f

    TimerTab(tabs["Zaman"], root, store)
    EconomyTab(tabs["Ekonomi"], match)
    team = TeamTab(tabs["Takım"], store)
    notes = NotesTab(tabs["Notlar"], root, store)
    history = HistoryTab(tabs["Geçmiş"], store, match, ddir)

    def on_tab(_e=None):
        store.set("tab", nb.index("current"))
        history.refresh_lists()
        notes._refill()

    nb.bind("<<NotebookTabChanged>>", on_tab)
    try:
        nb.select(int(store.get("tab", 0)))
    except (tk.TclError, ValueError):
        pass

    root.bind("<F1>", lambda _e: match.add("W"))
    root.bind("<F2>", lambda _e: match.add("L"))
    root.bind("<F3>", lambda _e: match.undo())

    def on_close():
        notes.flush()
        team.refresh()
        store.set("geometry", root.geometry())
        store.save()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.mainloop()


if __name__ == "__main__":
    main()
