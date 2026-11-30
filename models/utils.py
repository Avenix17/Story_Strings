# Small helpers shared by the model classes.
import uuid
from datetime import datetime, timezone


def new_id() -> str:
    """Return a unique string ID (used for userID, elementID, linkID, etc.)."""
    return uuid.uuid4().hex


def now() -> datetime:
    """Grabs current time in UTC, so that timestamps compare correctly across platforms."""
    return datetime.now(timezone.utc)