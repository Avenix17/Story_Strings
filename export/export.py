"""ExportService: full JSON backups, restore, and readable exports (FR-4, US-2).

Backups contain every storyboard the logged-in user owns, so they can be
restored after data loss. Readable exports (Markdown now, PDF later) are for
sharing or printing one storyboard and cannot be restored.
"""
import json
import os
import sqlite3
import tempfile
from dataclasses import dataclass, field
from typing import Callable, Optional

from auth.auth import AuthService
from data.storyboard_store import StoryboardOwnerMismatchError, StoryboardStore
from models import ElementType, Storyboard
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


class ExportError(Exception):
    """Base class; the message is safe to show to the user."""


class InvalidBackupError(ExportError):
    pass


class StoryboardNotFoundError(ExportError):
    pass


@dataclass
class RestoreResult:
    restored: list[str] = field(default_factory=list)  # storyboard titles
    skipped: list[str] = field(default_factory=list)


class ExportService:
    def __init__(self, auth: AuthService, store: StoryboardStore,
                 on_change: Optional[Callable[[Storyboard], None]] = None):
        """`on_change` is called with each storyboard a restore saves
        (pass SyncManager.queue_change, as with StoryboardEditor)."""
        self._auth = auth
        self._store = store
        self._on_change = on_change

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
        _write_text(path, json.dumps(self.create_backup(), indent=2, ensure_ascii=False))
        return path

    def read_backup(self, path: str) -> dict:
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            raise InvalidBackupError("Backup file not found.") from None
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise InvalidBackupError("That file is not a StoryStrings backup.") from None

    def restore_backup(self, backup: dict) -> RestoreResult:
        """Load storyboards from a backup into the current user's account.

        A storyboard that still exists is replaced by the backup's version;
        one that was deleted is recreated. Storyboards are always restored
        as the current user's. The whole backup is checked before anything
        is written, so a damaged file changes nothing.
        """
        user = self._auth.require_user()
        boards = _parse_backup(backup)
        result = RestoreResult()
        for board in boards:
            board.owner_id = user.user_id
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

    # Readable exports
    def export_markdown(self, storyboard_id: str) -> str:
        board = self._load(storyboard_id)
        lines = [f"# {board.title}", "",
                 f"_Last modified {board.last_modified:%Y-%m-%d %H:%M} UTC_", ""]

        for type_, heading in _SECTION_TITLES.items():
            elements = [e for e in board.elements.values() if e.type is type_]
            if not elements:
                continue
            lines += [f"## {heading}", ""]
            for e in elements:
                lines += [f"### {e.title}", ""]
                if e.description:
                    lines += [e.description, ""]

        if board.links:
            lines += ["## Connections", ""]
            for link in board.links:
                source = board.elements[link.source_element_id].title
                target = board.elements[link.target_element_id].title
                relation = f" *{link.relationship}* " if link.relationship else " "
                lines.append(f"- **{source}**{relation}→ **{target}**")
            lines.append("")

        if not board.elements:
            lines += ["_This storyboard is empty._", ""]
        return "\n".join(lines)

    def write_markdown(self, storyboard_id: str, path: str) -> str:
        _write_text(path, self.export_markdown(storyboard_id))
        return path

    def _load(self, storyboard_id: str) -> Storyboard:
        user = self._auth.require_user()
        board = self._store.get(storyboard_id)
        if board is None or board.owner_id != user.user_id:
            raise StoryboardNotFoundError("Storyboard not found.")
        return board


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


def _write_text(path: str, text: str) -> None:
    """Write via a temp file and rename, so a crash never leaves a half-written file."""
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        os.remove(tmp)
        raise
