from dataclasses import dataclass, field

from .utils import new_id


@dataclass
class ElementLink:
    """A connection between two StoryElements (for example: character -> plot point)."""
    source_element_id: str
    target_element_id: str
    relationship: str = ""
    link_id: str = field(default_factory=new_id)

    def __post_init__(self):
        if self.source_element_id == self.target_element_id:
            raise ValueError("an element cannot be linked to itself")

    def involves(self, element_id: str) -> bool:
        return element_id in (self.source_element_id, self.target_element_id)

    def to_dict(self) -> dict:
        return {
            "link_id": self.link_id,
            "source_element_id": self.source_element_id,
            "target_element_id": self.target_element_id,
            "relationship": self.relationship,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ElementLink":
        return cls(
            source_element_id=data["source_element_id"],
            target_element_id=data["target_element_id"],
            relationship=data.get("relationship", ""),
            link_id=data["link_id"],
        )