"""ExportService: full JSON backups, restore, and readable exports (FR-4, US-2).

Backups contain every storyboard the logged-in user owns, so they can be
restored after data loss. Readable exports (Markdown and PDF) are for
sharing or printing one storyboard and cannot be restored.
"""
import json
import os
import re
import sqlite3
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional, Union

from fpdf import FPDF

from auth.auth import AuthService
from data.storyboard_store import StoryboardOwnerMismatchError, StoryboardStore
from models import ElementType, StoryElement, Storyboard
from models.utils import now

BACKUP_FORMAT = "storystrings-backup"
BACKUP_VERSION = 1

# Section headings for readable exports, in display order.
_SECTION_TITLES = {
    ElementType.CHARACTER: "Characters",
    ElementType.SETTING: "Settings",
    ElementType.PLOT: "Plot",
    ElementType.MYTHOLOGY: "Mythology",
}

FontPair = tuple[str, str]  # (regular .ttf, bold .ttf)
AUTO = "auto"


def _font_candidates() -> list[FontPair]:
    windows = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    linux = Path("/usr/share/fonts/truetype/dejavu")
    mac = Path("/System/Library/Fonts/Supplemental")
    return [
        (str(windows / "DejaVuSans.ttf"), str(windows / "DejaVuSans-Bold.ttf")),
        (str(windows / "segoeui.ttf"), str(windows / "segoeuib.ttf")),
        (str(windows / "arial.ttf"), str(windows / "arialbd.ttf")),
        (str(linux / "DejaVuSans.ttf"), str(linux / "DejaVuSans-Bold.ttf")),
        (str(mac / "Arial.ttf"), str(mac / "Arial Bold.ttf")),
    ]


def find_unicode_font() -> Optional[FontPair]:
    """A regular+bold TrueType font on this computer that covers more than
    Western European text, or None if none of the usual ones is installed."""
    for regular, bold in _font_candidates():
        if os.path.isfile(regular) and os.path.isfile(bold):
            return regular, bold
    return None


class ExportError(Exception):
    """Base class; the message is safe to show to the user."""


class InvalidBackupError(ExportError):
    pass


class StoryboardNotFoundError(ExportError):
    pass


@dataclass
class RestorePreview:
    """What restoring a backup would do, by storyboard title.

    new:       not in the account now (never existed, or deleted); will be recreated
    updated:   exists, and the backup copy is newer; will be replaced
    unchanged: exists with the same content; nothing to do
    conflicts: exists and was edited after the backup; kept unless overwrite_newer=True
    blocked:   belongs to another account; never touched
    """
    new: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)


@dataclass
class RestoreResult:
    restored: list[str] = field(default_factory=list)    # storyboard titles
    unchanged: list[str] = field(default_factory=list)
    kept_newer: list[str] = field(default_factory=list)  # conflicts left alone
    skipped: list[str] = field(default_factory=list)     # blocked


class ExportService:
    def __init__(self, auth: AuthService, store: StoryboardStore,
                 on_change: Optional[Callable[[Storyboard], None]] = None,
                 pdf_fonts: Union[FontPair, None, str] = AUTO):
        """`on_change` is called with each storyboard a restore saves
        (pass SyncManager.queue_change, as with StoryboardEditor).

        `pdf_fonts` is a (regular, bold) pair of .ttf paths for PDF export.
        "auto" looks for a common system font; None uses the PDF built-in
        font, which only covers Western European characters.
        """
        self._auth = auth
        self._store = store
        self._on_change = on_change
        self._pdf_fonts = find_unicode_font() if pdf_fonts == AUTO else pdf_fonts

    # Backups
    def create_backup(self) -> dict:
        """Every storyboard the current user owns, as JSON-ready data."""
        user = self._auth.require_user()
        boards = [self._store.get(s.storyboard_id)
                  for s in self._store.list_for_owner(user.user_id)]
        return {
            "format": BACKUP_FORMAT,
            "version": BACKUP_VERSION,
            "exported_at": now().isoformat(),
            "user": {"user_id": user.user_id, "email": user.email},
            "storyboards": [b.to_dict() for b in boards if b is not None],
        }

    def write_backup(self, path: str) -> str:
        """Write a full backup to `path` as JSON and return the path."""
        text = json.dumps(self.create_backup(), indent=2, ensure_ascii=False)
        _write_bytes(path, text.encode("utf-8"))
        return path

    def read_backup(self, path: str) -> dict:
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            raise InvalidBackupError("Backup file not found.") from None
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise InvalidBackupError("That file is not a StoryStrings backup.") from None

    def preview_restore(self, backup: dict) -> RestorePreview:
        """Describe what restore_backup() would do, without changing anything.
        Use it to show the user a confirmation before restoring."""
        user = self._auth.require_user()
        preview = RestorePreview()
        for board in _parse_backup(backup):
            getattr(preview, self._classify(board, user.user_id)).append(board.title)
        return preview

    def restore_backup(self, backup: dict, overwrite_newer: bool = False) -> RestoreResult:
        """Load storyboards from a backup into the current user's account.

        Deleted storyboards are recreated and older ones are replaced.
        A storyboard edited after the backup was made is kept as it is,
        unless `overwrite_newer` is True. Another account's storyboards are
        never touched. The whole backup is checked before anything is
        written, so a damaged file changes nothing.

        Restored storyboards are stamped with the current time, so sync
        treats the restore as the latest edit instead of undoing it.
        """
        user = self._auth.require_user()
        boards = _parse_backup(backup)
        result = RestoreResult()
        for board in boards:
            kind = self._classify(board, user.user_id)
            if kind == "unchanged":
                result.unchanged.append(board.title)
                continue
            if kind == "blocked":
                result.skipped.append(board.title)
                continue
            if kind == "conflicts" and not overwrite_newer:
                result.kept_newer.append(board.title)
                continue

            board.owner_id = user.user_id
            board.touch()
            try:
                self._store.save(board)
            except (StoryboardOwnerMismatchError, sqlite3.IntegrityError):
                # Its IDs belong to another account's data; never overwrite that.
                result.skipped.append(board.title)
                continue
            result.restored.append(board.title)
            if self._on_change:
                self._on_change(board)
        return result

    def _classify(self, backup_board: Storyboard, user_id: str) -> str:
        """Which RestorePreview list a storyboard from a backup belongs in."""
        current = self._store.get(backup_board.storyboard_id)
        if current is None:
            return "new"
        if current.owner_id != user_id:
            return "blocked"
        if _content(current) == _content(backup_board):
            return "unchanged"
        if backup_board.last_modified > current.last_modified:
            return "updated"
        # Edited since the backup, or a timestamp tie with different content:
        # either way, overwriting could lose work.
        return "conflicts"

    # Readable exports
    def export_markdown(self, storyboard_id: str) -> str:
        board = self._load(storyboard_id)
        lines = [f"# {_md(board.title)}", "", f"_{_modified_line(board)}_", ""]
        for heading, elements in _sections(board):
            lines += [f"## {heading}", ""]
            for e in elements:
                lines += [f"### {_md(e.title)}", ""]
                if e.description:
                    lines += [_md(e.description), ""]

        connections = _connections(board)
        if connections:
            lines += ["## Connections", ""]
            for source, relationship, target in connections:
                relation = f" *{_md(relationship)}* " if relationship else " "
                lines.append(f"- **{_md(source)}**{relation}→ **{_md(target)}**")
            lines.append("")

        if not board.elements:
            lines += [f"_{_EMPTY}_", ""]
        return "\n".join(lines)

    def write_markdown(self, storyboard_id: str, path: str) -> str:
        _write_bytes(path, self.export_markdown(storyboard_id).encode("utf-8"))
        return path

    def export_pdf(self, storyboard_id: str) -> bytes:
        board = self._load(storyboard_id)
        pdf = _StoryPDF(self._pdf_fonts)
        pdf.set_title(board.title)
        pdf.add_page()
        pdf.heading(board.title, 22)
        pdf.note(_modified_line(board))

        for heading, elements in _sections(board):
            pdf.heading(heading, 16, space_before=6)
            for e in elements:
                pdf.heading(e.title, 12, space_before=2)
                if e.description:
                    pdf.paragraph(e.description)

        connections = _connections(board)
        if connections:
            pdf.heading("Connections", 16, space_before=6)
            for source, relationship, target in connections:
                middle = f" \u2014 {relationship} " if relationship else " "
                pdf.paragraph(f"\u2022 {source}{middle}\u2192 {target}")

        if not board.elements:
            pdf.note(_EMPTY)
        return bytes(pdf.output())

    def write_pdf(self, storyboard_id: str, path: str) -> str:
        _write_bytes(path, self.export_pdf(storyboard_id))
        return path

    def _load(self, storyboard_id: str) -> Storyboard:
        user = self._auth.require_user()
        board = self._store.get(storyboard_id)
        if board is None or board.owner_id != user.user_id:
            raise StoryboardNotFoundError("Storyboard not found.")
        return board


def _content(board: Storyboard) -> dict:
    """A storyboard's data without its timestamp, for "is this the same?" checks."""
    data = board.to_dict()
    del data["last_modified"]
    return data


# File names

# Characters Windows forbids in file names (and control characters).
_UNSAFE_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_WINDOWS_NAMES = {"CON", "PRN", "AUX", "NUL",
                           *(f"COM{i}" for i in range(1, 10)),
                           *(f"LPT{i}" for i in range(1, 10))}
_MAX_NAME_LENGTH = 100


def suggested_filename(title: str, extension: str) -> str:
    """A safe default file name for exporting a storyboard,
    e.g. "Act 1: The Fall" + "pdf" -> "Act 1 The Fall.pdf"."""
    name = _UNSAFE_FILENAME_CHARS.sub("", title)
    name = re.sub(r"\s+", " ", name).strip()
    name = name[:_MAX_NAME_LENGTH].rstrip(". ")  # Windows drops trailing dots/spaces
    if not name:
        name = "storyboard"
    elif name.split(".")[0].upper() in _RESERVED_WINDOWS_NAMES:
        name = f"{name}_"
    return f"{name}.{extension.lstrip('.')}"


def backup_filename(when: Optional[datetime] = None) -> str:
    """e.g. "storystrings-backup-2026-12-01.json"."""
    return f"storystrings-backup-{(when or now()):%Y-%m-%d}.json"


# Readable-export layout (shared by Markdown and PDF)

_EMPTY = "This storyboard is empty."

_MD_SPECIAL = re.compile(r"([\\`*_\[\]<>#|])")
_MD_LIST_MARKER = re.compile(r"^(\s*)([-+=])", re.M)     # "- item", "+ item", "==="
_MD_NUMBERED = re.compile(r"^(\s*\d+)([.)])", re.M)      # "1. item", "2) item"


def _md(text: str) -> str:
    """Escape user text so Markdown shows it literally instead of formatting it."""
    text = _MD_SPECIAL.sub(r"\\\1", text)
    text = _MD_LIST_MARKER.sub(r"\1\\\2", text)
    return _MD_NUMBERED.sub(r"\1\\\2", text)


def _modified_line(board: Storyboard) -> str:
    return f"Last modified {board.last_modified:%Y-%m-%d %H:%M} UTC"


def _sections(board: Storyboard) -> list[tuple[str, list[StoryElement]]]:
    """(heading, elements) for each element type that has any, in display order."""
    sections = []
    for type_, heading in _SECTION_TITLES.items():
        elements = [e for e in board.elements.values() if e.type is type_]
        if elements:
            sections.append((heading, elements))
    return sections


def _connections(board: Storyboard) -> list[tuple[str, str, str]]:
    """(source title, relationship, target title) for each link."""
    return [(board.elements[l.source_element_id].title, l.relationship,
             board.elements[l.target_element_id].title) for l in board.links]


# Stand-ins for common characters the PDF built-in font cannot draw.
_LATIN1_FALLBACKS = str.maketrans({
    "\u2014": "-", "\u2013": "-", "\u2192": "->", "\u2022": "-",
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2026": "...",
})


class _StoryPDF(FPDF):
    def __init__(self, fonts: Optional[FontPair]):
        super().__init__(format="letter")
        self.set_margins(20, 20, 20)
        self.set_auto_page_break(True, margin=20)
        self._unicode = fonts is not None
        if self._unicode:
            self.add_font("Body", "", fonts[0])
            self.add_font("Body", "B", fonts[1])
            self._family = "Body"
        else:
            self._family = "Helvetica"

    def footer(self):
        self.set_y(-15)
        self.set_font(self._family, "", 9)
        self.set_text_color(120)
        self.cell(0, 10, f"Page {self.page_no()}", align="C")

    def _text(self, text: str) -> str:
        if self._unicode:
            return text
        text = text.translate(_LATIN1_FALLBACKS)
        return text.encode("latin-1", "replace").decode("latin-1")

    def _write(self, text: str, size: float, style: str = "", gray: int = 0):
        self.set_font(self._family, style, size)
        self.set_text_color(gray)
        self.multi_cell(0, size * 0.5, self._text(text), align="L",
                        new_x="LMARGIN", new_y="NEXT")

    def heading(self, text: str, size: float, space_before: float = 0):
        self.ln(space_before)
        self._write(text, size, "B")
        self.ln(1.5)

    def paragraph(self, text: str):
        self._write(text, 11)
        self.ln(2)

    def note(self, text: str):
        self._write(text, 10, gray=110)
        self.ln(2)


def _parse_backup(backup: dict) -> list[Storyboard]:
    if not isinstance(backup, dict) or backup.get("format") != BACKUP_FORMAT:
        raise InvalidBackupError("That file is not a StoryStrings backup.")
    if backup.get("version") != BACKUP_VERSION:
        raise InvalidBackupError("This backup was made by a different version of StoryStrings.")
    boards = []
    try:
        for data in backup["storyboards"]:
            board = Storyboard.from_dict(data)
            for link in board.links:
                if (link.source_element_id not in board.elements
                        or link.target_element_id not in board.elements):
                    raise ValueError("link points to a missing element")
            boards.append(board)
    except (KeyError, TypeError, ValueError):
        raise InvalidBackupError("The backup file is damaged and could not be restored.") from None
    return boards


def _write_bytes(path: str, data: bytes) -> None:
    """Write via a temp file and rename, so a crash never leaves a half-written file."""
    directory = os.path.dirname(os.path.abspath(path))
    try:
        fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
    except FileNotFoundError:
        raise ExportError("That folder does not exist.") from None
    except PermissionError:
        raise ExportError("StoryStrings is not allowed to save files in that folder.") from None
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        os.remove(tmp)
        raise
