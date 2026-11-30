from enum import Enum


class ElementType(str, Enum):
    """The kinds of story elements a user can create."""
    CHARACTER = "character"
    SETTING = "setting"
    PLOT = "plot"
    MYTHOLOGY = "mythology"