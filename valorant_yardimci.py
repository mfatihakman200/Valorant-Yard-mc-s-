"""
Valorant Yan Panel (Yardımcı)

Oyuna hiçbir şekilde bağlanmaz: ekran okumaz, bellek okumaz, oyun işlemine
dokunmaz. Elle kullanılan bir yan panelidir:
  - Elle başlatılan geri sayım zamanlayıcıları (ekle/sil, hepsini sıfırla)
  - Maç skoru: tur kazandık/kaybettik, kayıp serisi takibi
  - Ekonomi takibi (kredi girip harcama/kazanç ekleme)
  - Kişisel not defteri (strat, callout notları), otomatik kaydedilir
  - Saydamlık ayarı ve her zaman üstte sabitleme

Kullanım: python valorant_yardimci.py
Exe: pyinstaller --onefile --windowed valorant_yardimci.py
"""

import os
import sys
import time
import tkinter as tk

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

NOTES_FILE = os.path.join(BASE_DIR, "notlar.txt")

BG = "#1b1d23"
PANEL = "#262932"
HOVER = "#3a3e4a"
FG = "#e6e6e6"
MUTED = "#8a8f9c"
ACCENT = "#ff4655"
GOOD = "#4cd08a"
FONT = ("Segoe UI", 9)
MONO = ("Consolas", 13, "bold")


def flat_button(parent, text, command, width=None):
    kwargs = dict(text=text, command=command, bg=PANEL, fg=FG, relief="flat",
                  activebackground=HOVER, activeforeground=FG, font=FONT)
    if width:
        kwargs["width"] = width
    return tk.Button(parent, **kwargs)


class CountdownTimer:
    """Elle başlatılan geri sayım. Zaman monotonic saatle hesaplanır."""

    def __init__(self, parent, root, label, seconds, on_remove=None):
        self.root = root
        self.total = seconds
        self.remaining = float(seconds)
        self.end_time = None
        self.job = None

        self.frame = tk.Frame(parent, bg=PANEL)
        self.frame.pack(fill="x", padx=8, pady=3)

        tk.Label(self.frame, text=label, width=10, anchor="w",
                 bg=PANEL, fg=FG, font=FONT).pack(side="left", padx=(6, 0))
        self.value = tk.Label(self.frame, text=self._fmt(), width=6,
                              bg=PANEL, fg=ACCENT, font=MONO)
        self.value.pack(side="left")
        flat_button(self.frame, "Başlat/Durdur", self.toggle).pack(side="left", padx=2)
        flat_button(self.frame, "↺", self.reset, width=2).pack(side="left")
        if on_remove is not None:
            flat_button(self.frame, "×", lambda: on_remove(self), width=2).pack(side="left")

    def _fmt(self):
        secs = max(0, int(round(self.remaining)))
        m, s = divmod(secs, 60)
        return f"{m:02d}:{s:02d}"

    def toggle(self):
        if self.end_time is None:
            self.start()
        else:
            self.stop()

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
            self.root.bell()
            self._flash(8)
            return
        self.job = self.root.after(200, self._tick)

    def _flash(self, times):
        """Süre bitince etiketi kırmızı/zemin renkleri arasında yanıp söndürür."""
        if times <= 0:
            self.value.config(bg=PANEL)
            return
        color = ACCENT if times % 2 == 0 else PANEL
        self.value.config(bg=color)
        self.root.after(350, lambda: self._flash(times - 1))


class TimerBoard:
    """Birden fazla zamanlayıcıyı yönetir: ekle, sil, hepsini sıfırla."""

    PRESETS = [("Buy phase", 30), ("Round", 100), ("Ultimate", 45), ("Spike", 45)]

    def __init__(self, parent, root):
        self.root = root
        self.timers = []

        self.container = tk.Frame(parent, bg=BG)
        self.container.pack(fill="x")

        for name, secs in self.PRESETS:
            self._add(name, secs)

        add = tk.Frame(parent, bg=BG)
        add.pack(fill="x", padx=8, pady=(2, 0))
        self.name_entry = tk.Entry(add, width=10, bg=PANEL, fg=FG,
                                   insertbackground=FG, relief="flat", font=FONT)
        self.name_entry.insert(0, "Özel")
        self.name_entry.pack(side="left", padx=(6, 2))
        self.sec_entry = tk.Entry(add, width=5, bg=PANEL, fg=FG,
                                  insertbackground=FG, relief="flat", font=FONT)
        self.sec_entry.insert(0, "60")
        self.sec_entry.pack(side="left", padx=2)
        tk.Label(add, text="sn", bg=BG, fg=MUTED, font=FONT).pack(side="left")
        flat_button(add, "Ekle", self._add_custom).pack(side="left", padx=4)
        flat_button(add, "Hepsini sıfırla", self.reset_all).pack(side="right", padx=6)

    def _add(self, name, secs):
        t = CountdownTimer(self.container, self.root, name, secs,
                           on_remove=self._remove)
        self.timers.append(t)

    def _add_custom(self):
        try:
            secs = int(self.sec_entry.get().strip())
        except ValueError:
            return
        if secs <= 0:
            return
        name = self.name_entry.get().strip()[:10] or "Özel"
        self._add(name, secs)

    def _remove(self, timer):
        timer.destroy()
        self.timers.remove(timer)

    def reset_all(self):
        for t in self.timers:
            t.reset()


class Score:
    """Maç skoru, tur sayısı ve kayıp serisi."""

    def __init__(self, parent):
        self.ours = 0
        self.theirs = 0
        self.streak_loss = 0

        frame = tk.Frame(parent, bg=PANEL)
        frame.pack(fill="x", padx=8, pady=3)

        self.score_label = tk.Label(frame, bg=PANEL, fg=FG, font=MONO)
        self.score_label.pack(pady=(6, 0))
        self.info_label = tk.Label(frame, bg=PANEL, fg=MUTED, font=FONT)
        self.info_label.pack()

        row = tk.Frame(frame, bg=PANEL)
        row.pack(pady=(4, 6))
        flat_button(row, "Tur kazandık", self.win).pack(side="left", padx=2)
        flat_button(row, "Tur kaybettik", self.lose).pack(side="left", padx=2)
        flat_button(row, "Maçı sıfırla", self.reset).pack(side="left", padx=2)

        self._refresh()

    @property
    def round_no(self):
        return self.ours + self.theirs + 1

    def win(self):
        self.ours += 1
        self.streak_loss = 0
        self._refresh()

    def lose(self):
        self.theirs += 1
        self.streak_loss += 1
        self._refresh()

    def reset(self):
        self.ours = self.theirs = self.streak_loss = 0
        self._refresh()

    def _refresh(self):
        self.score_label.config(text=f"{self.ours} - {self.theirs}")
        self.info_label.config(
            text=f"Tur {self.round_no}  •  Kayıp serisi: {self.streak_loss}")


class Economy:
    """Kredi takibi: mevcut krediyi gir, harca veya kazan."""

    def __init__(self, parent):
        self.credits = 0

        frame = tk.Frame(parent, bg=PANEL)
        frame.pack(fill="x", padx=8, pady=3)

        top = tk.Frame(frame, bg=PANEL)
        top.pack(fill="x", padx=6, pady=(4, 2))
        tk.Label(top, text="Kredi:", bg=PANEL, fg=FG, font=FONT).pack(side="left")
        self.credit_label = tk.Label(top, text="0", bg=PANEL, fg=ACCENT, font=MONO)
        self.credit_label.pack(side="left", padx=6)

        row = tk.Frame(frame, bg=PANEL)
        row.pack(fill="x", padx=6, pady=(0, 4))
        self.amount = tk.Entry(row, width=8, bg=BG, fg=FG,
                               insertbackground=FG, relief="flat", font=FONT)
        self.amount.insert(0, "0")
        self.amount.pack(side="left")
        for text, cmd in (("Harca", self.spend), ("Kazan", self.earn),
                          ("Ayarla", self.set_exact), ("Sıfır", self.zero)):
            flat_button(row, text, cmd).pack(side="left", padx=2)

    def _read(self):
        try:
            return int(self.amount.get().replace(".", "").replace(",", "").strip())
        except ValueError:
            return None

    def _refresh(self):
        self.credit_label.config(text=f"{self.credits:,}".replace(",", "."))

    def spend(self):
        v = self._read()
        if v is not None:
            self.credits = max(0, self.credits - v)
            self._refresh()

    def earn(self):
        v = self._read()
        if v is not None:
            self.credits += v
            self._refresh()

    def set_exact(self):
        v = self._read()
        if v is not None:
            self.credits = max(0, v)
            self._refresh()

    def zero(self):
        self.credits = 0
        self.amount.delete(0, "end")
        self.amount.insert(0, "0")
        self._refresh()


class NotesPanel:
    def __init__(self, parent):
        frame = tk.Frame(parent, bg=PANEL)
        frame.pack(fill="both", expand=True, padx=8, pady=3)

        self.text = tk.Text(frame, height=8, wrap="word", bg=BG, fg=FG,
                            insertbackground=FG, relief="flat", font=FONT,
                            padx=6, pady=6)
        self.text.pack(fill="both", expand=True, padx=6, pady=6)
        self.text.bind("<FocusOut>", lambda _e: self.save())
        self.load()

    def load(self):
        if os.path.exists(NOTES_FILE):
            try:
                with open(NOTES_FILE, "r", encoding="utf-8") as f:
                    self.text.insert("1.0", f.read())
            except OSError:
                pass

    def save(self):
        try:
            with open(NOTES_FILE, "w", encoding="utf-8") as f:
                f.write(self.text.get("1.0", "end-1c"))
        except OSError:
            pass


def section(parent, title):
    tk.Label(parent, text=title, anchor="w", bg=BG, fg=MUTED,
             font=FONT).pack(fill="x", padx=12, pady=(8, 0))


def main():
    root = tk.Tk()
    root.title("Valorant Yardımcı")
    root.configure(bg=BG)
    root.geometry("340x720+40+60")

    # Ayarlar: saydamlık ve her zaman üstte
    settings = tk.Frame(root, bg=BG)
    settings.pack(fill="x", padx=10, pady=(6, 0))
    tk.Label(settings, text="VALORANT YARDIMCI", bg=BG, fg=ACCENT,
             font=("Segoe UI", 10, "bold")).pack(side="left")

    topmost = tk.BooleanVar(value=True)

    def apply_topmost():
        root.attributes("-topmost", topmost.get())

    tk.Checkbutton(settings, text="Üstte", variable=topmost, command=apply_topmost,
                   bg=BG, fg=FG, selectcolor=PANEL, activebackground=BG,
                   activeforeground=FG, font=FONT).pack(side="right")

    opacity = tk.Scale(root, from_=30, to=100, orient="horizontal", showvalue=False,
                       label="Saydamlık", bg=BG, fg=MUTED, troughcolor=PANEL,
                       highlightthickness=0, font=FONT,
                       command=lambda v: root.attributes("-alpha", int(v) / 100))
    opacity.set(92)
    opacity.pack(fill="x", padx=12)
    root.attributes("-alpha", 0.92)
    apply_topmost()

    section(root, "Maç skoru")
    Score(root)

    section(root, "Zamanlayıcılar")
    TimerBoard(root, root)

    section(root, "Ekonomi")
    Economy(root)

    section(root, "Not defteri")
    notes = NotesPanel(root)

    def on_close():
        notes.save()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.mainloop()


if __name__ == "__main__":
    main()
