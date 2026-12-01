"""StoryStrings desktop client (the UIClient component).

Screens match the web UI (web/): log in / register, storyboard list, and the
storyboard editor with a bulletin-board view and a list view. Everything goes
through AuthService and StoryboardEditor, so accounts, ownership checks and
auto-save are the real ones, not a demo.
"""
import os
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

from auth.auth import AuthError, AuthService
from data.storyboard_store import StoryboardStore
from data.user_store import UserStore
from models import ElementType, Storyboard
from storyboard.storyboard import StoryboardEditor, StoryboardError

from . import theme
from .board_canvas import BoardActions, CorkBoard

TYPES = [t.value for t in ElementType]


def default_db_path() -> str:
    """Per-user database, so it does not depend on where the app is launched from."""
    home = Path(os.environ.get("STORYSTRINGS_HOME", Path.home() / ".storystrings"))
    home.mkdir(parents=True, exist_ok=True)
    return str(home / "storystrings.db")


# ---------------------------------------------------------------- app shell
class App(tk.Tk):
    def __init__(self, db_path: str | None = None):
        super().__init__()
        db_path = db_path or default_db_path()
        self.users = UserStore(db_path)
        self.boards = StoryboardStore(db_path)
        self.auth = AuthService(self.users)
        self.editor = StoryboardEditor(self.auth, self.boards)

        self.title("StoryStrings")
        self.geometry("1100x820")
        self.minsize(900, 680)
        self.configure(bg=theme.BG)
        self._style_ttk()

        header = tk.Frame(self, bg=theme.BRAND)
        header.pack(fill="x")
        home = theme.label(header, "StoryStrings", 15, "bold", fg=theme.WHITE, cursor="hand2")
        home.pack(side="left", padx=20, pady=10)
        home.bind("<Button-1>", lambda _e: self.show_home())
        self.userbar = tk.Frame(header, bg=theme.BRAND)
        self.user_label = theme.label(self.userbar, "", 10, fg=theme.WHITE)
        self.user_label.pack(side="left", padx=10)
        theme.button(self.userbar, "Log out", self.logout, "secondary", on_dark=True).pack(side="left")

        self.body = tk.Frame(self, bg=theme.BG)
        self.body.pack(fill="both", expand=True)
        self.view: tk.Frame | None = None
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.show_login()

    def _style_ttk(self) -> None:
        style = ttk.Style(self)
        style.configure("TCombobox", padding=4)
        self.option_add("*TCombobox*Listbox.font", theme.font(10))

    def _close(self) -> None:
        self.users.close()
        self.boards.close()
        self.destroy()

    def _swap(self, view: tk.Frame) -> None:
        if self.view is not None:
            self.view.destroy()
        self.view = view
        view.pack(fill="both", expand=True)

    def show_login(self) -> None:
        self.userbar.pack_forget()
        self._swap(LoginView(self.body, self))

    def show_home(self) -> None:
        user = self.auth.current_user()
        if user is None:
            return self.show_login()
        self.user_label.configure(text=user.email)
        self.userbar.pack(side="right", padx=20)
        self._swap(ListView(self.body, self))

    def show_editor(self, storyboard_id: str) -> None:
        self._swap(EditorView(self.body, self, storyboard_id))

    def logout(self) -> None:
        self.auth.logout()
        self.show_login()


# ---------------------------------------------------------------- login
class LoginView(tk.Frame):
    def __init__(self, parent, app: App):
        super().__init__(parent, bg=theme.BG)
        self.app = app
        self.register_mode = False
        self.email = tk.StringVar()
        self.password = tk.StringVar()

        box = theme.card(self, padx=24, pady=20)
        box.place(relx=0.5, rely=0.3, anchor="n", width=380)
        self.title = theme.label(box, "Log in", 14, "bold", fg=theme.BRAND)
        self.title.pack(anchor="w", pady=(0, 10))

        theme.label(box, "Email", 10, "bold").pack(anchor="w")
        self.email_entry = theme.entry(box, self.email, width=40)
        self.email_entry.pack(fill="x", ipady=4, pady=(2, 10))
        theme.label(box, "Password", 10, "bold").pack(anchor="w")
        pw = theme.entry(box, self.password, width=40, show="•")
        pw.pack(fill="x", ipady=4, pady=(2, 6))

        self.error = theme.label(box, "", 9, fg=theme.DANGER, wraplength=330, justify="left")
        self.error.pack(anchor="w", pady=(0, 6))
        self.submit = theme.button(box, "Log in", self.on_submit)
        self.submit.pack(anchor="w")
        self.toggle = theme.label(box, "Need an account? Register", 9, fg=theme.BRAND, cursor="hand2")
        self.toggle.configure(font=(theme.FONT, 9, "underline"))
        self.toggle.pack(anchor="w", pady=(12, 0))
        self.toggle.bind("<Button-1>", lambda _e: self.set_mode(not self.register_mode))

        for widget in (self.email_entry, pw):
            widget.bind("<Return>", lambda _e: self.on_submit())
        self.email_entry.focus_set()

    def set_mode(self, register: bool) -> None:
        self.register_mode = register
        self.title.configure(text="Register" if register else "Log in")
        self.submit.configure(text="Create account" if register else "Log in")
        self.toggle.configure(text="Have an account? Log in" if register
                              else "Need an account? Register")
        self.error.configure(text="")

    def on_submit(self) -> None:
        email, password = self.email.get(), self.password.get()
        try:
            if self.register_mode:
                self.app.auth.register(email, password)
            self.app.auth.login(email, password)
        except AuthError as e:
            self.error.configure(text=str(e))
            return
        self.app.show_home()


# ---------------------------------------------------------------- storyboard list
class ListView(tk.Frame):
    def __init__(self, parent, app: App):
        super().__init__(parent, bg=theme.BG)
        self.app = app
        wrap = tk.Frame(self, bg=theme.BG)
        wrap.pack(fill="both", expand=True, padx=40, pady=24)

        form = theme.card(wrap, padx=16, pady=14)
        form.pack(fill="x", pady=(0, 18))
        theme.label(form, "New storyboard", 10, "bold").pack(anchor="w")
        row = tk.Frame(form, bg=theme.WHITE)
        row.pack(fill="x", pady=(4, 0))
        self.title_var = tk.StringVar()
        title = theme.entry(row, self.title_var, width=40)
        title.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 12))
        title.bind("<Return>", lambda _e: self.create())
        theme.button(row, "Create", self.create).pack(side="left")
        self.error = theme.label(form, "", 9, fg=theme.DANGER)
        self.error.pack(anchor="w")
        title.focus_set()

        self.list = theme.ScrollFrame(wrap)
        self.list.pack(fill="both", expand=True)
        self.render()

    def render(self) -> None:
        for child in self.list.inner.winfo_children():
            child.destroy()
        summaries = self.app.editor.list_storyboards()
        if not summaries:
            theme.label(self.list.inner, "No storyboards yet. Create your first one above.",
                        10, fg=theme.MUTED).pack(anchor="w")
        for summary in summaries:
            count = len(self.app.editor.open_storyboard(summary.storyboard_id).elements)
            row = tk.Frame(self.list.inner, bg=theme.WHITE)
            row.pack(fill="x", pady=5)
            tk.Frame(row, bg=theme.BRAND, width=5).pack(side="left", fill="y")
            theme.label(row, summary.title, 12, "bold", bg=theme.WHITE).pack(
                side="left", padx=14, pady=12)
            theme.button(row, "Delete", lambda s=summary: self.delete(s), "danger").pack(
                side="right", padx=(6, 12))
            theme.button(row, "Open", lambda s=summary: self.app.show_editor(s.storyboard_id)).pack(
                side="right")
            theme.label(row, f"{count} element{'' if count == 1 else 's'} · "
                             f"{summary.last_modified.astimezone().strftime('%x')}",
                        9, fg=theme.MUTED, bg=theme.WHITE).pack(side="right", padx=14)

    def create(self) -> None:
        try:
            board = self.app.editor.create_storyboard(self.title_var.get())
        except StoryboardError as e:
            self.error.configure(text=str(e))
            return
        self.app.show_editor(board.storyboard_id)

    def delete(self, summary) -> None:
        if messagebox.askyesno("Delete storyboard",
                               f'Delete "{summary.title}" and everything in it?\n'
                               "This cannot be undone.", parent=self):
            self.app.editor.delete_storyboard(summary.storyboard_id)
            self.render()


# ---------------------------------------------------------------- editor
class EditorView(tk.Frame):
    def __init__(self, parent, app: App, storyboard_id: str):
        super().__init__(parent, bg=theme.BG)
        self.app = app
        self.editor = app.editor
        self.sid = storyboard_id
        self.board: Storyboard = self.editor.open_storyboard(storyboard_id)
        self.mode = "board"

        wrap = tk.Frame(self, bg=theme.BG)
        wrap.pack(fill="both", expand=True, padx=24, pady=(14, 10))

        # Top bar: back, title, save status
        top = tk.Frame(wrap, bg=theme.BG)
        top.pack(fill="x")
        theme.button(top, "← All storyboards", app.show_home, "secondary").pack(side="left")
        self.name = tk.StringVar(value=self.board.title)
        name = tk.Entry(top, textvariable=self.name, font=theme.font(15, "bold"), fg=theme.BRAND,
                        bg=theme.BG, relief="flat", highlightthickness=1,
                        highlightbackground=theme.BG, highlightcolor=theme.BRAND_MID,
                        insertbackground=theme.BRAND)
        name.pack(side="left", fill="x", expand=True, padx=12, ipady=3)
        name.bind("<Return>", lambda _e: (self.rename(), self.focus_set()))
        name.bind("<FocusOut>", lambda _e: self.rename())
        self.status = theme.label(top, "", 9, fg=theme.MUTED)
        self.status.pack(side="right")

        self.error = theme.label(wrap, "", 9, fg=theme.DANGER, anchor="w")
        self.error.pack(fill="x")

        self._build_add_form(wrap)

        toggle = tk.Frame(wrap, bg=theme.BG)
        toggle.pack(fill="x", pady=(10, 6))
        self.board_btn = theme.button(toggle, "Board", lambda: self.set_mode("board"))
        self.board_btn.pack(side="left", padx=(0, 8))
        self.list_btn = theme.button(toggle, "List", lambda: self.set_mode("list"), "secondary")
        self.list_btn.pack(side="left")

        self.stage = tk.Frame(wrap, bg=theme.BG)
        self.stage.pack(fill="both", expand=True)

        self.cork: CorkBoard | None = None
        self.list_panel: ListPanel | None = None
        self.set_mode("board")

    # ----- add form -----
    def _build_add_form(self, parent) -> None:
        form = theme.card(parent, padx=14, pady=10)
        form.pack(fill="x")
        theme.label(form, "Add an element", 11, "bold", fg=theme.BRAND).grid(
            row=0, column=0, columnspan=4, sticky="w", pady=(0, 6))
        self.type_var = tk.StringVar(value=TYPES[0])
        self.title_var = tk.StringVar()
        self.desc_var = tk.StringVar()

        theme.label(form, "Type", 9, "bold").grid(row=1, column=0, sticky="w")
        theme.label(form, "Title", 9, "bold").grid(row=1, column=1, sticky="w", padx=(12, 0))
        theme.label(form, "Description", 9, "bold").grid(row=1, column=2, sticky="w", padx=(12, 0))
        theme.combobox(form, [theme.TYPE_LABELS[t] for t in TYPES], width=12).grid(
            row=2, column=0, sticky="w")
        self.type_box = form.grid_slaves(row=2, column=0)[0]
        self.type_box.current(0)
        title = theme.entry(form, self.title_var, width=24)
        title.grid(row=2, column=1, sticky="ew", padx=(12, 0), ipady=3)
        desc = theme.entry(form, self.desc_var, width=40)
        desc.grid(row=2, column=2, sticky="ew", padx=(12, 12), ipady=3)
        theme.button(form, "Add element", self.add_element).grid(row=2, column=3)
        form.columnconfigure(1, weight=1)
        form.columnconfigure(2, weight=2)
        for widget in (title, desc):
            widget.bind("<Return>", lambda _e: self.add_element())

    def add_element(self) -> None:
        type_ = TYPES[self.type_box.current()]
        if self._act(lambda: self.editor.add_element(
                self.sid, self.title_var.get(), type_, self.desc_var.get().strip())):
            self.title_var.set("")
            self.desc_var.set("")
            self.refresh()

    # ----- modes -----
    def set_mode(self, mode: str) -> None:
        self.mode = mode
        for child in self.stage.winfo_children():
            child.destroy()
        self.cork = self.list_panel = None
        for btn, kind in ((self.board_btn, "primary" if mode == "board" else "secondary"),
                          (self.list_btn, "primary" if mode == "list" else "secondary")):
            fg, bg, hover = ((theme.WHITE, theme.BRAND, theme.BRAND_DARK) if kind == "primary"
                             else (theme.BRAND, theme.BRAND_LIGHT, "#d0dcec"))
            btn.configure(fg=fg, bg=bg, activeforeground=fg, activebackground=hover)
            btn.bind("<Enter>", lambda _e, b=btn, c=hover: b.configure(bg=c))
            btn.bind("<Leave>", lambda _e, b=btn, c=bg: b.configure(bg=c))

        if mode == "board":
            hint = theme.label(self.stage, "Drag notes around the board. Drag from a note's red pin onto "
                               "another note to tie a string between them. Click a string to edit or remove it.",
                               9, fg=theme.MUTED, justify="left", anchor="w")
            hint.pack(fill="x", pady=(0, 6))
            hint.bind("<Configure>", lambda e: hint.configure(wraplength=e.width))
            frame = tk.Frame(self.stage, bg="#5b3a1e", padx=8, pady=8)
            frame.pack(fill="both", expand=True)
            self.cork = CorkBoard(frame, BoardActions(
                move=self.on_move, edit=self.edit_element, delete=self.delete_element,
                link=self.on_link, edit_link=self.edit_link, remove_link=self.remove_link,
                error=self.set_error))
            self.cork.pack(fill="both", expand=True)
            self.cork.set_board(self.board)
        else:
            self.list_panel = ListPanel(self.stage, self)
            self.list_panel.pack(fill="both", expand=True)
            self.list_panel.render(self.board)

    # ----- plumbing -----
    def set_error(self, message: str) -> None:
        self.error.configure(text=message)

    def _act(self, fn) -> bool:
        """Run an editor call; show its error message instead of crashing."""
        try:
            fn()
        except StoryboardError as e:
            self.set_error(str(e))
            return False
        self.set_error("")
        self.status.configure(text=f"Saved {datetime.now().strftime('%I:%M:%S %p').lstrip('0')}")
        return True

    def refresh(self) -> None:
        self.board = self.editor.open_storyboard(self.sid)
        if self.cork:
            self.cork.set_board(self.board)
        if self.list_panel:
            self.list_panel.render(self.board)

    # ----- actions (shared by both views) -----
    def rename(self) -> None:
        title = self.name.get().strip()
        if title == self.board.title:
            return
        if self._act(lambda: self.editor.rename_storyboard(self.sid, title)):
            self.board.title = title
        else:
            self.name.set(self.board.title)

    def on_move(self, element_id: str, x: float, y: float) -> None:
        if self._act(lambda: self.editor.move_element(self.sid, element_id, x, y)):
            self.board.elements[element_id].move_to(x, y)

    def edit_element(self, element_id: str) -> None:
        element = self.board.elements[element_id]
        result = EditElementDialog(self, element.title, element.description).result
        if result and self._act(lambda: self.editor.update_element(
                self.sid, element_id, result[0], result[1])):
            self.refresh()

    def delete_element(self, element_id: str) -> None:
        if self._act(lambda: self.editor.remove_element(self.sid, element_id)):
            self.refresh()     # also drops every string to or from it

    def on_link(self, source_id: str, target_id: str) -> None:
        relationship = simpledialog.askstring(
            "Connect", 'How are these connected? (optional, e.g. "lives in")', parent=self)
        if relationship is None:      # Cancel means "never mind"
            return
        if self._act(lambda: self.editor.link_elements(self.sid, source_id, target_id, relationship.strip())):
            self.refresh()

    def edit_link(self, link_id: str) -> None:
        link = next(l for l in self.board.links if l.link_id == link_id)
        relationship = simpledialog.askstring("Relationship", "Relationship",
                                              initialvalue=link.relationship, parent=self)
        if relationship is not None and self._act(
                lambda: self.editor.update_link(self.sid, link_id, relationship)):
            self.refresh()

    def remove_link(self, link_id: str) -> None:
        if self._act(lambda: self.editor.remove_link(self.sid, link_id)):
            self.refresh()


# ---------------------------------------------------------------- list view
class ListPanel(tk.Frame):
    """The web UI's List view: four columns plus a connect form."""

    def __init__(self, parent, editor_view: EditorView):
        super().__init__(parent, bg=theme.BG)
        self.view = editor_view
        self.scroll = theme.ScrollFrame(self)
        self.scroll.pack(fill="both", expand=True)

    def render(self, board: Storyboard) -> None:
        inner = self.scroll.inner
        for child in inner.winfo_children():
            child.destroy()
        titles = {e.element_id: e.title for e in board.elements.values()}

        columns = tk.Frame(inner, bg=theme.BG)
        columns.pack(fill="x", pady=(0, 14))
        for i, type_ in enumerate(TYPES):
            columns.columnconfigure(i, weight=1, uniform="col")
            col = tk.Frame(columns, bg=theme.BRAND_LIGHT, padx=10, pady=8)
            col.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            theme.label(col, f"{type_.capitalize()}s", 11, "bold", fg=theme.BRAND).pack(anchor="w", pady=(0, 6))
            for el in (e for e in board.elements.values() if e.type.value == type_):
                self._element_card(col, board, el, titles)

        self._connect_form(inner, board)

    def _element_card(self, parent, board, el, titles) -> None:
        card = tk.Frame(parent, bg=theme.WHITE)
        card.pack(fill="x", pady=4)
        tk.Frame(card, bg=theme.TYPE_COLORS[el.type.value], width=4).pack(side="left", fill="y")
        body = tk.Frame(card, bg=theme.WHITE, padx=8, pady=6)
        body.pack(side="left", fill="both", expand=True)
        theme.label(body, el.title, 10, "bold", wraplength=170, justify="left").pack(anchor="w")
        if el.description:
            theme.label(body, el.description, 9, wraplength=170, justify="left").pack(anchor="w")
        connections = []
        for link in board.links:
            if link.source_element_id == el.element_id:
                other, arrow = link.target_element_id, "→"
            elif link.target_element_id == el.element_id:
                other, arrow = link.source_element_id, "←"
            else:
                continue
            rel = f" ({link.relationship})" if link.relationship else ""
            connections.append(f"{arrow} {titles[other]}{rel}")
        if connections:
            theme.label(body, "  ·  ".join(connections), 8, fg=theme.MUTED, wraplength=170,
                        justify="left").pack(anchor="w")
        buttons = tk.Frame(body, bg=theme.WHITE)
        buttons.pack(anchor="w", pady=(4, 0))
        theme.button(buttons, "Edit", lambda: self.view.edit_element(el.element_id),
                     "secondary", small=True).pack(side="left", padx=(0, 4))
        theme.button(buttons, "Delete", lambda: self.view.delete_element(el.element_id),
                     "danger", small=True).pack(side="left")

    def _connect_form(self, parent, board) -> None:
        form = theme.card(parent, padx=14, pady=10)
        form.pack(fill="x", pady=(0, 14))
        theme.label(form, "Connect two elements", 11, "bold", fg=theme.BRAND).grid(
            row=0, column=0, columnspan=4, sticky="w", pady=(0, 6))
        ids = list(board.elements)
        options = [f"{board.elements[i].title} ({board.elements[i].type.value})" for i in ids]
        for col, text in enumerate(("From", "To", "Relationship")):
            theme.label(form, text, 9, "bold").grid(row=1, column=col, sticky="w", padx=(0 if col == 0 else 12, 0))
        source = theme.combobox(form, options, width=28)
        target = theme.combobox(form, options, width=28)
        relationship = tk.StringVar()
        source.grid(row=2, column=0, sticky="ew")
        target.grid(row=2, column=1, sticky="ew", padx=(12, 0))
        theme.entry(form, relationship, width=24).grid(row=2, column=2, sticky="ew", padx=(12, 12), ipady=3)
        if ids:
            source.current(0)
            target.current(1 if len(ids) > 1 else 0)

        def connect() -> None:
            if not ids:
                return self.view.set_error("Add at least two elements first.")
            if self.view._act(lambda: self.view.editor.link_elements(
                    self.view.sid, ids[source.current()], ids[target.current()], relationship.get().strip())):
                self.view.refresh()

        theme.button(form, "Connect", connect).grid(row=2, column=3)
        for col in (0, 1, 2):
            form.columnconfigure(col, weight=1)

        for link in board.links:
            row = tk.Frame(form, bg=theme.WHITE)
            row.grid(row=3 + board.links.index(link), column=0, columnspan=4, sticky="ew", pady=(8, 0))
            tk.Frame(row, bg=theme.BRAND_LIGHT, height=1).pack(fill="x", pady=(0, 6))
            line = tk.Frame(row, bg=theme.WHITE)
            line.pack(fill="x")
            rel = f"— {link.relationship} →" if link.relationship else "→"
            theme.label(line, f"{board.elements[link.source_element_id].title}  {rel}  "
                              f"{board.elements[link.target_element_id].title}", 10).pack(side="left")
            theme.button(line, "Remove", lambda l=link.link_id: self.view.remove_link(l),
                         "danger", small=True).pack(side="right")


# ---------------------------------------------------------------- dialogs
class EditElementDialog(tk.Toplevel):
    """Edit an element's title and description. `.result` is (title, description) or None."""

    def __init__(self, parent, title: str, description: str):
        super().__init__(parent, bg=theme.WHITE)
        self.title("Edit element")
        self.transient(parent.winfo_toplevel())
        self.resizable(False, False)
        self.result = None

        body = tk.Frame(self, bg=theme.WHITE, padx=18, pady=16)
        body.pack()
        theme.label(body, "Title", 10, "bold").pack(anchor="w")
        self.title_var = tk.StringVar(value=title)
        title_entry = theme.entry(body, self.title_var, width=44)
        title_entry.pack(fill="x", ipady=4, pady=(2, 10))
        theme.label(body, "Description", 10, "bold").pack(anchor="w")
        self.desc = tk.Text(body, width=44, height=6, font=theme.font(10), wrap="word", relief="flat",
                            highlightthickness=1, highlightbackground=theme.BRAND_MID,
                            highlightcolor=theme.BRAND)
        self.desc.insert("1.0", description)
        self.desc.pack(pady=(2, 12))
        buttons = tk.Frame(body, bg=theme.WHITE)
        buttons.pack(anchor="e")
        theme.button(buttons, "Cancel", self.destroy, "secondary").pack(side="left", padx=(0, 8))
        theme.button(buttons, "Save", self.save).pack(side="left")

        self.bind("<Escape>", lambda _e: self.destroy())
        title_entry.bind("<Return>", lambda _e: self.save())
        title_entry.focus_set()
        self.grab_set()
        self.wait_window(self)

    def save(self) -> None:
        self.result = (self.title_var.get(), self.desc.get("1.0", "end").strip())
        self.destroy()


def run() -> None:
    App().mainloop()
