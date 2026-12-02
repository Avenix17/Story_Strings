# Small helpers shared by the model classes.
import uuid
from datetime import datetime, timezone


def new_id() -> str:
    """Return a unique string ID (used for userID, elementID, linkID, etc.)."""
    return uuid.uuid4().hex


def now() -> datetime:
    """Grabs current time in UTC, so that timestamps compare correctly across platforms."""
    return datetime.now(timezone.utc)


def parse_time(value: str) -> datetime:
    """Parse an ISO timestamp. Accepts a trailing "Z" (what browsers send);
    a time with no timezone is taken as UTC. Raises ValueError if invalid."""
    if not isinstance(value, str):
        raise ValueError("timestamp must be text")
    text = value.strip()
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    when = datetime.fromisoformat(text)
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when
