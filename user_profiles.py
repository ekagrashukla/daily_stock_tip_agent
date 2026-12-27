from bson import ObjectId


AVATARS = ("👤", "🦊", "🐼", "🐯", "🐨", "🦁", "🐻", "🐰")
DEFAULT_AVATAR = AVATARS[0]
INTERESTS = (
    "Technology", "Healthcare", "Financials", "Consumer goods", "Energy",
    "Industrials", "Real estate", "Materials", "Utilities",
    "Communication services", "ETFs", "Dividend stocks",
)


def normalize_interests(value: str | list[str]) -> list[str]:
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if not isinstance(value, list) or any(
        not isinstance(item, str) or not item.strip() or len(item) > 200 for item in value
    ):
        raise RuntimeError("The saved investment interests are invalid.")
    return value


def public_user(document: dict) -> dict:
    avatar = document.get("avatar", DEFAULT_AVATAR)
    if avatar not in AVATARS:
        raise RuntimeError("The saved profile avatar is invalid.")
    return {
        "id": str(document["_id"]),
        "name": document.get("name", ""),
        "email": document["email"],
        "location": document.get("location", ""),
        "investment_interests": normalize_interests(document.get("investment_interests", [])),
        "avatar": avatar,
    }


def save(database, user_id: str, name: str, location: str, interests: list[str], avatar: str | None) -> dict:
    name = name.strip()
    location = location.strip()
    if not name or len(name) > 80:
        raise ValueError("Display name must be between 1 and 80 characters.")
    if len(location) > 100:
        raise ValueError("Location must be at most 100 characters.")
    if not isinstance(interests, list) or any(
        not isinstance(interest, str) or not interest.strip() or len(interest) > 200
        for interest in interests
    ):
        raise ValueError("Investment interests are invalid.")
    if avatar not in AVATARS:
        raise ValueError("Choose an avatar.")
    if not ObjectId.is_valid(user_id):
        raise RuntimeError("Could not identify the account.")

    fields = {
        "name": name,
        "location": location,
        "investment_interests": interests,
        "avatar": avatar,
    }
    result = database["users"].update_one({"_id": ObjectId(user_id)}, {"$set": fields})
    if result.matched_count != 1:
        raise RuntimeError("Account no longer exists.")
    return fields
