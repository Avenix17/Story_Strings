from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from .element_link import ElementLink
from .element_type import ElementType
from .story_element import StoryElement
from .utils import new_id, now


@dataclass
class Storyboard:
    """A user's storyboard project: its elements and the links between them."""
    title: str
    owner_id: str
    storyboard_id: str = field(default_factory=new_id)
    created_date: datetime = field(default_factory=now)
    last_modified: datetime = field(default_factory=now)
    elements: dict[str, StoryElement] = field(default_factory=dict)
    links: list[ElementLink] = field(default_factory=list)

    def touch(self) -> None:
        """Mark the storyboard as changed (SyncManager uses last_modified)."""
        self.last_modified = now()

    # Elements
    def add_element(self, title: str, type: ElementType,
                    description: str = "") -> StoryElement:
        element = StoryElement(title=title, type=type, description=description)
        self.elements[element.element_id] = element
        self.touch()
        return element

    def get_element(self, element_id: str) -> Optional[StoryElement]:
        return self.elements.get(element_id)

    def update_element(self, element_id: str, title: Optional[str] = None,
                       description: Optional[str] = None) -> None:
        self._require(element_id).update_details(title, description)
        self.touch()

    def move_element(self, element_id: str, x: float, y: float) -> None:
        """Place an element on the bulletin board."""
        self._require(element_id).move_to(x, y)
        self.touch()

    def remove_element(self, element_id: str) -> None:
        """Delete an element and every link that points to or from it."""
        self._require(element_id)
        del self.elements[element_id]
        self.links = [l for l in self.links if not l.involves(element_id)]
        self.touch()

    # Links
    def link_elements(self, source_id: str, target_id: str,
                      relationship: str = "") -> ElementLink:
        self._require(source_id)
        self._require(target_id)
        link = ElementLink(source_id, target_id, relationship)
        self.links.append(link)
        self.touch()
        return link

    def update_link(self, link_id: str, relationship: str) -> None:
        """Change the label on an existing link (for example "lives in")."""
        for link in self.links:
            if link.link_id == link_id:
                link.relationship = relationship
                self.touch()
                return
        raise KeyError(f"no link with id {link_id}")

    def remove_link(self, link_id: str) -> None:
        before = len(self.links)
        self.links = [l for l in self.links if l.link_id != link_id]
        if len(self.links) == before:
            raise KeyError(f"no link with id {link_id}")
        self.touch()

    def links_for(self, element_id: str) -> list[ElementLink]:
        return [l for l in self.links if l.involves(element_id)]

    # Serialization (used by SyncService and ExportService)
    # autoSave(), exportData() and createBackup() from the class diagram
    # need file/database access, so they belong in data/ and export/.
    # They all start from to_dict().
    def to_dict(self) -> dict:
        return {
            "storyboard_id": self.storyboard_id,
            "owner_id": self.owner_id,
            "title": self.title,
            "created_date": self.created_date.isoformat(),
            "last_modified": self.last_modified.isoformat(),
            "elements": [e.to_dict() for e in self.elements.values()],
            "links": [l.to_dict() for l in self.links],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Storyboard":
        board = cls(
            title=data["title"],
            owner_id=data["owner_id"],
            storyboard_id=data["storyboard_id"],
            created_date=datetime.fromisoformat(data["created_date"]),
            last_modified=datetime.fromisoformat(data["last_modified"]),
        )
        for e in data.get("elements", []):
            element = StoryElement.from_dict(e)
            board.elements[element.element_id] = element
        board.links = [ElementLink.from_dict(l) for l in data.get("links", [])]
        return board

    def _require(self, element_id: str) -> StoryElement:
        try:
            return self.elements[element_id]
        except KeyError:
            raise KeyError(f"no element with id {element_id}") from None