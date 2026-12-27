from datetime import datetime, timedelta, timezone
from typing import NamedTuple
from uuid import uuid4

from pymongo.errors import DuplicateKeyError


LIMIT = 3
WINDOW = timedelta(hours=24)
RESERVATION_LIFETIME = timedelta(minutes=5)


class QuotaStatus(NamedTuple):
    available: int
    reset_at: datetime | None
    pending: int


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _current_state(document: dict, now: datetime) -> dict:
    window_start = document["window_start"]
    if window_start is not None:
        window_start = _utc(window_start)
    used = document["used"]
    if window_start is not None and now >= window_start + WINDOW:
        window_start = None
        used = 0
    pending = [
        item for item in document["pending"]
        if _utc(item["expires_at"]) > now
    ]
    return {"window_start": window_start, "used": used, "pending": pending}


def _status(state: dict) -> QuotaStatus:
    start = state["window_start"]
    return QuotaStatus(
        available=max(0, LIMIT - state["used"] - len(state["pending"])),
        reset_at=start + WINDOW if start is not None else None,
        pending=len(state["pending"]),
    )


def get_status(database, user_id: str, now: datetime | None = None) -> QuotaStatus:
    now = now or datetime.now(timezone.utc)
    document = database["recommendation_quotas"].find_one({"_id": user_id})
    if document is None:
        return QuotaStatus(LIMIT, None, 0)
    return _status(_current_state(document, now))


def _change(database, user_id: str, action: str, reservation_id: str, now: datetime):
    quotas = database["recommendation_quotas"]
    if action == "reserve":
        try:
            quotas.update_one(
                {"_id": user_id},
                {"$setOnInsert": {"version": 0, "window_start": None, "used": 0, "pending": []}},
                upsert=True,
            )
        except DuplicateKeyError:
            pass

    for _ in range(100):
        document = quotas.find_one({"_id": user_id})
        if document is None:
            raise RuntimeError("Recommendation quota record not found.")
        state = _current_state(document, now)
        if action == "reserve":
            if _status(state).available == 0:
                return None
            state["pending"].append(
                {"id": reservation_id, "expires_at": now + RESERVATION_LIFETIME}
            )
        else:
            matching = any(item["id"] == reservation_id for item in state["pending"])
            if not matching:
                if action == "complete":
                    raise RuntimeError("Recommendation reservation expired; please try again.")
                return None
            state["pending"] = [item for item in state["pending"] if item["id"] != reservation_id]
            if action == "complete":
                if state["window_start"] is None:
                    state["window_start"] = now
                state["used"] += 1
        result = quotas.update_one(
            {"_id": user_id, "version": document["version"]},
            {"$set": state, "$inc": {"version": 1}},
        )
        if result.modified_count == 1:
            return _status(state)
    raise RuntimeError("Could not update the recommendation quota; please try again.")


def reserve(database, user_id: str, now: datetime | None = None) -> str | None:
    reservation_id = uuid4().hex
    status = _change(database, user_id, "reserve", reservation_id, now or datetime.now(timezone.utc))
    return reservation_id if status is not None else None


def complete(database, user_id: str, reservation_id: str, now: datetime | None = None) -> QuotaStatus:
    status = _change(database, user_id, "complete", reservation_id, now or datetime.now(timezone.utc))
    if status is None:
        raise RuntimeError("Could not complete the recommendation reservation.")
    return status


def cancel(database, user_id: str, reservation_id: str, now: datetime | None = None) -> None:
    _change(database, user_id, "cancel", reservation_id, now or datetime.now(timezone.utc))
