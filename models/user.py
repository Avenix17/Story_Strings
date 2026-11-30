from dataclasses import dataclass, field

from .utils import new_id

@dataclass
class User:
    """This class only holds the account data and state."""
    email: str
    password_hash: str
    user_id: str = field(default_factory=new_id)
    is_online: bool = False

    # This converts the object into plain dictionary data, which makes it easiery to send to cloud, save to file, or turn into JSON based on what we want
    def to_dict(self, include_hash: bool = False) -> dict:
        data = {
            "user_id": self.user_id,
            "email": self.email,
            "is_online": self.is_online,
        }

        # only for the database layer, never the exports
        if include_hash:
            data["password_hash"] = self.password_hash
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "User":
        return cls(
            email = data["email"],
            password_hash = data["password_hash"],
            user_id = data["user_id"],
            is_online = data.get("is_online", False),
        )

    