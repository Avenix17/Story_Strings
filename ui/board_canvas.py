"""The bulletin board: draggable notes tied together with red strings (FR-1).

This mirrors the web board (web/app.js):
  * drag a note to move it
  * drag from a note's red pin onto another note to tie a string between them
  * click a string to edit its label or remove it
The canvas only draws and reports what the user did; saving is done by the
callbacks in `actions` (see EditorView).
"""
import math
import random
import tkinter as tk
from typing import Callable, NamedTuple

from models import Storyboard

from . import theme

NOTE_W = 190             # logical note width; scaled for the screen's DPI
CORK = "#c49a6c"
PAPER = "#fffdf6"
PAPER_EDGE = "#e4dcc6"
SHADOW = "#8a6338"


class BoardActions(NamedTuple):
    """What the board can ask the rest of the app to do."""
    move: Callable[[str, float, float], None]      # element_id, x, y (logical units)
    edit: Callable[[str], None]                    # element_id
    delete: Callable[[str], None]                  # element_id
    link: Callable[[str, str], None]               # source_id, target_id
    edit_link: Callable[[str], None]               # link_id
    remove_link: Callable[[str], None]             # link_id
    error: Callable[[str], None]


def _tag_value(tags, prefix):
    for tag in tags:
        if tag.startswith(prefix):
            return tag[len(prefix):]
    return None


class CorkBoard(tk.Canvas):
    def __init__(self, parent, actions: BoardActions):
        super().__init__(parent, bg=CORK, highlightthickness=0, cursor="arrow")
        self.actions = actions
        self.board: Storyboard | None = None
        self.scale = self.winfo_fpixels("1i") / 96      # screen DPI vs 96
        self.note_w = NOTE_W * self.scale
        self._pos: dict[str, tuple[float, float]] = {}  # element_id -> (x, y) in pixels
        self._height: dict[str, float] = {}             # element_id -> note height in pixels
        self._drag = None
        self._string = None
        self._highlight = None

        self.bind("<Configure>", lambda _e: self._draw_background())
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._motion)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Motion>", self._hover)

    # ----- public -----
    @property
    def busy(self) -> bool:
        """True while the user is dragging a note or a string."""
        return self._drag is not None or self._string is not None

    def set_board(self, board: Storyboard) -> None:
        self.board = board
        self.redraw()

    def redraw(self) -> None:
        self.delete("all")
        self._draw_background()
        if not self.board:
            return
        elements = list(self.board.elements.values())
        self._pos = {}
        for i, el in enumerate(elements):
            if el.x is None or el.y is None:
                # Not placed yet: spot on a loose grid, like the web board.
                x = 24 + (i % 4) * (NOTE_W + 32) + ((i // 4) % 2) * 16
                y = 34 + (i // 4) * 170
            else:
                x, y = el.x, el.y
            self._pos[el.element_id] = (x * self.scale, y * self.scale)
        for el in elements:
            self._draw_note(el)
        self._draw_strings()

    # ----- drawing -----
    def _draw_background(self) -> None:
        """Cork speckle. Seeded so it looks the same every time."""
        self.delete("bg")
        w, h = max(self.winfo_width(), 1), max(self.winfo_height(), 1)
        rng = random.Random(7)
        for _ in range(int(w * h / 110)):
            x, y = rng.randrange(w), rng.randrange(h)
            color = "#a97f52" if rng.random() < 0.6 else "#d9bb91"
            r = 1 if rng.random() < 0.8 else 2
            self.create_oval(x - r, y - r, x + r, y + r, fill=color, outline="", tags="bg")
        self.tag_lower("bg")

    def _draw_note(self, el) -> None:
        s = self.scale
        x, y = self._pos[el.element_id]
        w = self.note_w
        pad = 10 * s
        id_tag = f"id:{el.element_id}"
        color = theme.TYPE_COLORS[el.type.value]

        def item(kind, *args, **kw):
            tags = ("note", id_tag) + tuple(kw.pop("extra", ()))
            return getattr(self, f"create_{kind}")(*args, tags=tags, **kw)

        cx, cy = x + pad, y + 20 * s
        tag_text = item("text", cx + 7 * s, cy, text=el.type.value.upper(), anchor="nw",
                        fill="white", font=theme.font(7, "bold"))
        bb = self.bbox(tag_text)
        pill = item("rectangle", bb[0] - 6 * s, bb[1] - 1, bb[2] + 6 * s, bb[3] + 1,
                    fill=color, outline=color)
        self.tag_lower(pill, tag_text)
        cy = bb[3] + 8 * s

        title = item("text", cx, cy, text=el.title, anchor="nw", width=w - 2 * pad,
                     font=theme.font(11, "bold"), fill=theme.TEXT)
        cy = self.bbox(title)[3] + 3 * s
        if el.description:
            desc = item("text", cx, cy, text=el.description, anchor="nw", width=w - 2 * pad,
                        font=theme.font(9), fill="#333333")
            cy = self.bbox(desc)[3] + 6 * s
        cy += 2 * s

        bx = cx
        for name, kind in (("Edit", "edit"), ("Delete", "delete")):
            fg = theme.DANGER if kind == "delete" else theme.BRAND
            txt = item("text", bx + 7 * s, cy + 2 * s, text=name, anchor="nw", fill=fg,
                       font=theme.font(8), extra=(f"btn-{kind}",))
            b = self.bbox(txt)
            box = item("rectangle", b[0] - 7 * s, b[1] - 2 * s, b[2] + 7 * s, b[3] + 2 * s,
                       fill=theme.WHITE, outline=fg, extra=(f"btn-{kind}",))
            self.tag_lower(box, txt)
            bx = b[2] + 7 * s + 8 * s
        height = cy + 24 * s - y

        paper = item("rectangle", x, y, x + w, y + height, fill=PAPER, outline=PAPER_EDGE,
                     extra=("paper",))
        shadow = self.create_rectangle(x + 3 * s, y + 4 * s, x + w + 3 * s, y + height + 4 * s,
                                       fill=SHADOW, outline="", tags=("note", id_tag))
        self.tag_lower(paper, pill)
        self.tag_lower(shadow, paper)
        self._height[el.element_id] = height

        # The red pin (drawn last so it sits on top).
        px, py = x + w / 2, y + 3 * s
        r = 9 * s
        item("oval", px - r, py - r, px + r, py + r, fill=theme.STRING, outline="#7a0a12",
             extra=("pin",))
        item("oval", px - r * 0.55, py - r * 0.6, px - r * 0.1, py - r * 0.15, fill="#ff8a8a",
             outline="", extra=("pin",))

    def _pin_point(self, element_id):
        x, y = self._pos[element_id]
        return x + self.note_w / 2, y + 3 * self.scale

    def _draw_strings(self) -> None:
        """A drooping curve from pin to pin, with the label at its middle."""
        self.delete("string")
        s = self.scale
        for link in self.board.links:
            if link.source_element_id not in self._pos or link.target_element_id not in self._pos:
                continue
            x1, y1 = self._pin_point(link.source_element_id)
            x2, y2 = self._pin_point(link.target_element_id)
            sag = 30 * s + math.hypot(x2 - x1, y2 - y1) * 0.15   # longer strings droop more
            cx, cy = (x1 + x2) / 2, (y1 + y2) / 2 + sag
            points = []
            for i in range(25):
                t = i / 24
                points += [(1 - t) ** 2 * x1 + 2 * (1 - t) * t * cx + t ** 2 * x2,
                           (1 - t) ** 2 * y1 + 2 * (1 - t) * t * cy + t ** 2 * y2]
            tags = ("string", f"link:{link.link_id}")
            self.create_line(*[p + 2 * s for p in points], fill="#6b4a26", width=4,
                             capstyle="round", joinstyle="round", tags=("string",))
            self.create_line(*points, fill=theme.STRING, width=3,
                             capstyle="round", joinstyle="round", tags=tags)
            if link.relationship:
                mx, my = (x1 + 2 * cx + x2) / 4, (y1 + 2 * cy + y2) / 4
                text = self.create_text(mx, my, text=link.relationship, fill="#5a0a10",
                                        font=theme.font(8, "bold"), tags=tags)
                b = self.bbox(text)
                box = self.create_rectangle(b[0] - 3, b[1] - 1, b[2] + 3, b[3] + 1,
                                            fill="#f7e9d2", outline="", tags=tags)
                self.tag_lower(box, text)
        self.tag_lower("string")      # strings go under the notes...
        self.tag_lower("bg")          # ...and the cork under everything

    # ----- hit testing -----
    def _hit(self, x, y, ignore=()):
        """Tags of the topmost thing at (x, y), ignoring the cork and `ignore` tags."""
        for item in reversed(self.find_overlapping(x - 3, y - 3, x + 3, y + 3)):
            tags = self.gettags(item)
            if "bg" in tags or any(t in tags for t in ignore):
                continue
            return tags
        return ()

    def _note_at(self, x, y, ignore=()):
        tags = self._hit(x, y, ignore)
        return _tag_value(tags, "id:") if "note" in tags else None

    def _hover(self, event) -> None:
        if self._drag or self._string:
            return
        tags = self._hit(event.x, event.y)
        if "pin" in tags:
            cursor = "crosshair"
        elif "btn-edit" in tags or "btn-delete" in tags or any(t.startswith("link:") for t in tags):
            cursor = "hand2"
        elif "note" in tags:
            cursor = "fleur"
        else:
            cursor = "arrow"
        self.configure(cursor=cursor)

    # ----- mouse -----
    def _press(self, event) -> None:
        tags = self._hit(event.x, event.y)
        element_id = _tag_value(tags, "id:")
        link_id = _tag_value(tags, "link:")
        if "pin" in tags:
            ox, oy = self._pin_point(element_id)
            line = self.create_line(ox, oy, event.x, event.y, fill=theme.STRING, width=3,
                                    dash=(6, 5), capstyle="round", tags="temp")
            self._string = {"source": element_id, "line": line, "origin": (ox, oy),
                            "start": (event.x, event.y), "moved": False}
        elif "btn-edit" in tags:
            self.actions.edit(element_id)
        elif "btn-delete" in tags:
            self.actions.delete(element_id)
        elif "note" in tags:
            self.tag_raise(f"id:{element_id}")
            self._drag = {"id": element_id, "last": (event.x, event.y)}
            self.configure(cursor="fleur")
        elif link_id:
            self._string_menu(event, link_id)

    def _motion(self, event) -> None:
        if self._drag:
            self._drag_note(event)
        elif self._string:
            st = self._string
            ox, oy = st["origin"]
            self.coords(st["line"], ox, oy, event.x, event.y)
            if abs(event.x - st["start"][0]) + abs(event.y - st["start"][1]) > 5:
                st["moved"] = True
            target = self._note_at(event.x, event.y, ignore=("temp",))
            self._set_highlight(target if target != st["source"] else None)

    def _drag_note(self, event) -> None:
        d = self._drag
        eid = d["id"]
        x, y = self._pos[eid]
        s = self.scale
        # Keep the whole note (and its pin) on the board.
        nx = min(max(0, x + event.x - d["last"][0]), max(0, self.winfo_width() - self.note_w - 4 * s))
        ny = min(max(9 * s, y + event.y - d["last"][1]),
                 max(9 * s, self.winfo_height() - self._height[eid] - 5 * s))
        self.move(f"id:{eid}", nx - x, ny - y)
        self._pos[eid] = (nx, ny)
        d["last"] = (event.x, event.y)
        self._draw_strings()

    def _release(self, event) -> None:
        if self._drag:
            eid = self._drag["id"]
            self._drag = None
            x, y = self._pos[eid]
            self.actions.move(eid, round(x / self.scale), round(y / self.scale))   # auto-save
        elif self._string:
            st, self._string = self._string, None
            self.delete(st["line"])
            self._set_highlight(None)
            target = self._note_at(event.x, event.y)
            if target and target != st["source"]:
                self.actions.link(st["source"], target)
            elif target == st["source"] and st["moved"]:
                self.actions.error("An element cannot be linked to itself.")
        self._hover(event)

    def _set_highlight(self, element_id) -> None:
        if element_id == self._highlight:
            return
        if self._highlight:
            self.itemconfigure(f"id:{self._highlight}&&paper", outline=PAPER_EDGE, width=1, dash=())
        if element_id:
            self.itemconfigure(f"id:{element_id}&&paper", outline=theme.STRING, width=3, dash=(5, 3))
        self._highlight = element_id

    def _string_menu(self, event, link_id) -> None:
        menu = tk.Menu(self, tearoff=0, font=theme.font(9))
        menu.add_command(label="Edit label", command=lambda: self.actions.edit_link(link_id))
        menu.add_command(label="Remove string", command=lambda: self.actions.remove_link(link_id))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
