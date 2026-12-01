"""Colors, fonts and small widget helpers shared by the desktop screens.

The palette matches the web UI (web/style.css) so both clients look alike.
"""
import tkinter as tk
from tkinter import ttk

BRAND = "#13315c"        # main color
BRAND_DARK = "#0b2545"   # hover / pressed
BRAND_LIGHT = "#e6edf6"  # tints and column backgrounds
BRAND_MID = "#8da9c4"    # borders and accents
BG = "#f5f7fa"
WHITE = "#ffffff"
TEXT = "#1c2430"
MUTED = "#5d6b7e"
DANGER = "#b00020"
DANGER_LIGHT = "#fdeaed"
STRING = "#c1121f"       # the red string

FONT = "Segoe UI"

TYPE_COLORS = {
    "character": BRAND,
    "setting": "#2a7f62",
    "plot": "#a4551b",
    "mythology": "#6b3fa0",
}
TYPE_LABELS = {t: t.capitalize() for t in TYPE_COLORS}


def font(size=10, weight="normal"):
    return (FONT, size, weight)


def button(parent, text, command, kind="primary", small=False, on_dark=False):
    """A flat button. kind: primary | secondary | danger."""
    if kind == "primary":
        fg, bg, hover = WHITE, BRAND, BRAND_DARK
    elif kind == "danger":
        fg, bg, hover = DANGER, DANGER_LIGHT, "#f8d3d9"
    elif on_dark:
        fg, bg, hover = WHITE, BRAND_DARK, "#1d4478"
    else:  # secondary
        fg, bg, hover = BRAND, BRAND_LIGHT, "#d0dcec"
    btn = tk.Button(
        parent, text=text, command=command, fg=fg, bg=bg,
        activeforeground=fg, activebackground=hover,
        relief="flat", bd=0, cursor="hand2", highlightthickness=0,
        font=font(8 if small else 10), padx=7 if small else 14, pady=1 if small else 5,
    )
    btn.bind("<Enter>", lambda _e: btn.configure(bg=hover))
    btn.bind("<Leave>", lambda _e: btn.configure(bg=bg))
    return btn


def card(parent, **kwargs):
    """A white panel with a thin border (the web UI's .card)."""
    return tk.Frame(parent, bg=WHITE, highlightthickness=1,
                    highlightbackground=BRAND_LIGHT, **kwargs)


def label(parent, text, size=10, weight="normal", fg=TEXT, bg=None, **kwargs):
    return tk.Label(parent, text=text, font=font(size, weight), fg=fg,
                    bg=bg if bg is not None else parent.cget("bg"), **kwargs)


def entry(parent, textvariable=None, width=20, **kwargs):
    return tk.Entry(parent, textvariable=textvariable, width=width, font=font(10),
                    relief="flat", bg=WHITE, fg=TEXT, insertbackground=TEXT,
                    highlightthickness=1, highlightbackground=BRAND_MID,
                    highlightcolor=BRAND, **kwargs)


def combobox(parent, values, textvariable=None, width=18):
    return ttk.Combobox(parent, values=values, textvariable=textvariable,
                        state="readonly", width=width, font=font(10))


class ScrollFrame(tk.Frame):
    """A vertically scrolling container. Put widgets in `.inner`."""

    def __init__(self, parent, bg=BG):
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0)
        scrollbar = tk.Scrollbar(self, command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, bg=bg)
        window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.inner.bind("<Configure>", lambda _e: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(window, width=e.width))
        scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.bind("<Enter>", lambda _e: self.canvas.bind_all("<MouseWheel>", self._wheel))
        self.canvas.bind("<Leave>", lambda _e: self.canvas.unbind_all("<MouseWheel>"))

    def _wheel(self, event):
        self.canvas.yview_scroll(int(-event.delta / 120), "units")
