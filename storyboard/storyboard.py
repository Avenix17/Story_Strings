"""StoryboardEditor: create and edit the logged-in user's storyboards (FR-1, FR-2, US-1).

Every call goes through AuthService.require_user(), and every change is saved
to the StoryboardStore right away (auto-save). Objects returned from here are
snapshots: change them through the editor, not directly, or the change is not saved.
"""
from contextlib import contextmanager
from typing import Callable, Optional, Union

from auth.auth import AuthService
from data.storyboard_store import StoryboardStore, StoryboardSummary
from models import ElementLink, ElementType, StoryElement, Storyboard


class StoryboardError(Exception):
    """Base class; the message is safe to show to the user."""


class NotFoundError(StoryboardError):
    pass


class InvalidEditError(StoryboardError):
    pass


class StoryboardEditor:
    def __init__(self, auth: AuthService, store: StoryboardStore,
                 on_change: Optional[Callable[[Storyboard], None]] = None,
                 on_delete: Optional[Callable[[str], None]] = None):
        """`on_change` is called with each storyboard after it is saved, and
        `on_delete` with the ID of each storyboard that was deleted.
        Pass SyncManager.queue_change and queue_delete to hand both to the SyncService."""
        self._auth = auth
        self._store = store
        self._on_change = on_change
        self._on_delete = on_delete

    # Storyboards
    def create_storyboard(self, title: str) -> Storyboard:
        user = self._auth.require_user()
        board = Storyboard(title=self._clean_title(title), owner_id=user.user_id)
        self._save(board)
        return board

    def list_storyboards(self) -> list[StoryboardSummary]:
        return self._store.list_for_owner(self._auth.require_user().user_id)

    def open_storyboard(self, storyboard_id: str) -> Storyboard:
        return self._load(storyboard_id)

    def rename_storyboard(self, storyboard_id: str, title: str) -> Storyboard:
        board = self._load(storyboard_id)
        board.title = self._clean_title(title)
        board.touch()
        self._save(board)
        return board

    def delete_storyboard(self, storyboard_id: str) -> None:
        self._load(storyboard_id)  # ownership check
        self._store.delete(storyboard_id)
        if self._on_delete:
            self._on_delete(storyboard_id)

    # Elements
    def add_element(self, storyboard_id: str, title: str,
                    type: Union[ElementType, str], description: str = "") -> StoryElement:
        board = self._load(storyboard_id)
        element = board.add_element(self._clean_title(title), self._parse_type(type), description)
        self._save(board)
        return element

    def update_element(self, storyboard_id: str, element_id: str,
                       title: Optional[str] = None,
                       description: Optional[str] = None) -> StoryElement:
        board = self._load(storyboard_id)
        if title is not None:
            title = self._clean_title(title)
        with self._model_errors():
            board.update_element(element_id, title, description)
        self._save(board)
        return board.elements[element_id]

    def move_element(self, storyboard_id: str, element_id: str,
                     x: float, y: float) -> StoryElement:
        """Save where an element sits on the bulletin board."""
        board = self._load(storyboard_id)
        with self._model_errors():
            board.move_element(element_id, x, y)
        self._save(board)
        return board.elements[element_id]

    def remove_element(self, storyboard_id: str, element_id: str) -> None:
        """Delete an element and every link to or from it."""
        board = self._load(storyboard_id)
        with self._model_errors():
            board.remove_element(element_id)
        self._save(board)

    # Links
    def link_elements(self, storyboard_id: str, source_id: str, target_id: str,
                      relationship: str = "") -> ElementLink:
        board = self._load(storyboard_id)
        with self._model_errors():
            link = board.link_elements(source_id, target_id, relationship)
        self._save(board)
        return link

    def update_link(self, storyboard_id: str, link_id: str, relationship: str) -> None:
        board = self._load(storyboard_id)
        with self._model_errors():
            board.update_link(link_id, relationship.strip())
        self._save(board)

    def remove_link(self, storyboard_id: str, link_id: str) -> None:
        board = self._load(storyboard_id)
        with self._model_errors():
            board.remove_link(link_id)
        self._save(board)

    # Helpers
    def _load(self, storyboard_id: str) -> Storyboard:
        user = self._auth.require_user()
        board = self._store.get(storyboard_id)
        # Someone else's storyboard looks the same as a missing one, so IDs cannot be probed.
        if board is None or board.owner_id != user.user_id:
            raise NotFoundError("Storyboard not found.")
        return board

    def _save(self, board: Storyboard) -> None:
        self._store.save(board)
        if self._on_change:
            self._on_change(board)

    @staticmethod
    def _clean_title(title: str) -> str:
        title = (title or "").strip()
        if not title:
            raise InvalidEditError("Title cannot be empty.")
        return title

    @staticmethod
    def _parse_type(type: Union[ElementType, str]) -> ElementType:
        try:
            return ElementType(type)
        except ValueError:
            options = ", ".join(t.value for t in ElementType)
            raise InvalidEditError(f"Element type must be one of: {options}.") from None

    @staticmethod
    @contextmanager
    def _model_errors():
        """Turn the models' KeyError/ValueError into editor errors."""
        try:
            yield
        except KeyError as e:
            raise NotFoundError(str(e.args[0]).capitalize() + ".") from None
        except ValueError as e:
            raise InvalidEditError(str(e.args[0]).capitalize() + ".") from None
