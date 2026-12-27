import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from bson import ObjectId

import user_profiles


SESSION_LIFETIME = timedelta(days=30)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def create(database, user: dict) -> str:
    token = secrets.token_urlsafe(32)
    sessions = database["auth_sessions"]
    sessions.create_index("expires_at", expireAfterSeconds=0)
    sessions.insert_one(
        {
            "_id": token_hash(token),
            "user_id": user["id"],
            "expires_at": datetime.now(timezone.utc) + SESSION_LIFETIME,
        }
    )
    return token


def load_user(database, session_hash: str) -> dict | None:
    session = database["auth_sessions"].find_one(
        {"_id": session_hash, "expires_at": {"$gt": datetime.now(timezone.utc)}}
    )
    if session is None or not ObjectId.is_valid(session["user_id"]):
        return None
    user = database["users"].find_one({"_id": ObjectId(session["user_id"])})
    if user is None:
        return None
    return user_profiles.public_user(user)


def revoke(database, session_hash: str) -> None:
    database["auth_sessions"].delete_one({"_id": session_hash})
