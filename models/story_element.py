from dataclasses import dataclass, field
from typing import Optional

from .element_type import ElementType
from .utils import new_id


@dataclass
class StoryElement:
    """One piece of a story: a character, setting, plot point, or mythology."""
    title: str
    type: ElementType
    description: str = ""
    element_id: str = field(default_factory=new_id)

    def update_details(self, title: Optional[str] = None,
                       description: Optional[str] = None) -> None:
        """Change the title and/or description (None leaves a field alone)."""
        if title is not None:
            if not title.strip():
                raise ValueError("title cannot be empty")
            self.title = title
        if description is not None:
            self.description = description

    # delete_element() lives on Storyboard.remove_element(), because
    # deleting an element also has to remove the links that point to it.

    def to_dict(self) -> dict:
        return {
            "element_id": self.element_id,
            "title": self.title,
            "description": self.description,
            "type": self.type.value,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "StoryElement":
        return cls(
            title=data["title"],
            type=ElementType(data["type"]),
            description=data.get("description", ""),
            element_id=data["element_id"],
        )