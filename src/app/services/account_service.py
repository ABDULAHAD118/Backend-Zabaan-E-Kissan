"""
Accounts: email/phone + password users (email must be verified), JWT tokens, guest usage limits, and per-user
scan / chat history. All data lives in the same MongoDB database as crop prices.
"""
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
import jwt
import phonenumbers
from bson import ObjectId
from pymongo import ReturnDocument
from pymongo.database import Database

from ..core import config

logger = logging.getLogger(__name__)

_JWT_ALGO = "HS256"
_jwt_secret = config.JWT_SECRET
if not _jwt_secret:
    # Dev fallback only: tokens stop working whenever the server restarts
    _jwt_secret = secrets.token_urlsafe(48)
    logger.warning("JWT_SECRET is not set; using a temporary secret. Set it in .env for real use.")

QUOTA_KINDS = {"scan": config.GUEST_SCAN_LIMIT, "chat": config.GUEST_CHAT_LIMIT}


class GuestLimitReached(Exception):
    def __init__(self, kind: str, limit: int):
        super().__init__(f"Guest {kind} limit of {limit} reached")
        self.kind = kind
        self.limit = limit

    def detail(self) -> dict:
        return {"code": "guest_limit", "kind": self.kind, "limit": self.limit,
                "message": "Free guest limit reached. Create a free account to continue."}


# ── Indexes ───────────────────────────────────────────────────────────────────
def ensure_indexes(db: Database) -> None:
    db.users.create_index("phone", unique=True)
    # Partial: accounts made before email existed have no email field
    db.users.create_index("email", unique=True, partialFilterExpression={"email": {"$type": "string"}})
    db.guest_usage.create_index("guest_id", unique=True)
    db.scans.create_index([("user_id", 1), ("created_at", -1)])
    db.chat_threads.create_index([("user_id", 1), ("updated_at", -1)])
    db.chat_threads.create_index("thread_id", unique=True)
    db.chat_history.create_index([("thread_id", 1), ("timestamp", 1)])


# ── Phone / email / password / token ──────────────────────────────────────────
def normalize_phone(raw: str, country: str = "PK") -> Optional[str]:
    """National or international number for any country -> E.164 (+923001234567), or None if invalid."""
    try:
        num = phonenumbers.parse((raw or "").strip(), (country or "PK").upper())
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_valid_number(num):
        return None
    return phonenumbers.format_number(num, phonenumbers.PhoneNumberFormat.E164)


def normalize_email(raw: str) -> str:
    return (raw or "").strip().lower()


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


def create_token(user_id: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": user_id, "iat": now, "exp": now + timedelta(days=config.JWT_EXPIRE_DAYS)}
    return jwt.encode(payload, _jwt_secret, algorithm=_JWT_ALGO)


def decode_token(token: str, purpose: Optional[str] = None) -> Optional[str]:
    """User id from a token. Login tokens have no purpose; verify-link tokens have purpose="verify"."""
    try:
        payload = jwt.decode(token, _jwt_secret, algorithms=[_JWT_ALGO])
    except jwt.PyJWTError:
        return None
    return payload["sub"] if payload.get("purpose") == purpose else None


def create_verify_token(user_id: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": user_id, "purpose": "verify", "iat": now,
               "exp": now + timedelta(hours=config.VERIFY_EXPIRE_HOURS)}
    return jwt.encode(payload, _jwt_secret, algorithm=_JWT_ALGO)


def verify_link(user_id: str) -> str:
    return f"{config.PUBLIC_BASE_URL}/auth/verify?token={create_verify_token(user_id)}"


# ── Users ─────────────────────────────────────────────────────────────────────
def public_user(doc: dict) -> dict:
    return {
        "id": str(doc["_id"]),
        "name": doc.get("name", ""),
        "email": doc.get("email", ""),
        "email_verified": bool(doc.get("email_verified")),
        "phone": doc["phone"],
        "country_code": doc.get("country_code", ""),
        "country": doc.get("country", ""),
        "state_code": doc.get("state_code", ""),
        "state": doc.get("state", ""),
        "city": doc.get("city", ""),
        "created_at": doc.get("created_at"),
    }


def get_user(db: Database, user_id: str) -> Optional[dict]:
    try:
        return db.users.find_one({"_id": ObjectId(user_id)})
    except Exception:
        return None


def create_user(db: Database, name: str, email: str, phone: str, password: str, location: dict) -> dict:
    doc = {
        "name": name.strip(),
        "email": email,
        "email_verified": False,
        "phone": phone,
        **location,
        "password_hash": hash_password(password),
        "created_at": datetime.now(timezone.utc),
    }
    doc["_id"] = db.users.insert_one(doc).inserted_id
    return doc


_PROFILE_FIELDS = ("name", "country_code", "country", "state_code", "state", "city")


def update_user(db: Database, user_id: str, changes: dict) -> Optional[dict]:
    allowed = {k: v.strip() for k, v in changes.items() if k in _PROFILE_FIELDS and v is not None}
    if not allowed:
        return get_user(db, user_id)
    return db.users.find_one_and_update(
        {"_id": ObjectId(user_id)}, {"$set": allowed}, return_document=ReturnDocument.AFTER
    )


# ── Guest limits ──────────────────────────────────────────────────────────────
def guest_usage(db: Database, guest_id: str) -> dict:
    doc = db.guest_usage.find_one({"guest_id": guest_id}) or {}
    return {kind: {"used": doc.get(kind, 0), "limit": limit} for kind, limit in QUOTA_KINDS.items()}


def consume_guest_quota(db: Database, guest_id: str, kind: str) -> None:
    """Atomically count one use; raise GuestLimitReached if the guest is already at the limit."""
    limit = QUOTA_KINDS[kind]
    db.guest_usage.update_one({"guest_id": guest_id}, {"$setOnInsert": {"guest_id": guest_id}}, upsert=True)
    updated = db.guest_usage.find_one_and_update(
        {"guest_id": guest_id, "$or": [{kind: {"$lt": limit}}, {kind: {"$exists": False}}]},
        {"$inc": {kind: 1}},
    )
    if updated is None:
        raise GuestLimitReached(kind, limit)


def refund_guest_quota(db: Database, guest_id: str, kind: str) -> None:
    """Give a use back when the request failed on our side."""
    db.guest_usage.update_one({"guest_id": guest_id, kind: {"$gt": 0}}, {"$inc": {kind: -1}})


# ── Scan history ──────────────────────────────────────────────────────────────
def save_scan(db: Database, user_id: str, result: dict, client_id: Optional[str]) -> None:
    db.scans.insert_one({
        **result,
        "user_id": user_id,
        "client_id": client_id,
        "created_at": datetime.now(timezone.utc),
    })


def list_scans(db: Database, user_id: str, limit: int = 50) -> list:
    out = []
    for d in db.scans.find({"user_id": user_id}).sort("created_at", -1).limit(limit):
        d["id"] = d.pop("client_id", None) or str(d["_id"])
        d.pop("_id", None)
        d.pop("user_id", None)
        d["timestamp"] = d.pop("created_at").isoformat()
        out.append(d)
    return out


def clear_scans(db: Database, user_id: str) -> int:
    return db.scans.delete_many({"user_id": user_id}).deleted_count


# ── Chat history ──────────────────────────────────────────────────────────────
def thread_owner(db: Database, thread_id: str) -> Optional[str]:
    doc = db.chat_threads.find_one({"thread_id": thread_id}, {"user_id": 1})
    return doc["user_id"] if doc else None


def save_chat_turn(db: Database, user_id: str, thread_id: str, question: str, answer: str) -> None:
    now = datetime.now(timezone.utc)
    db.chat_history.insert_many([
        {"thread_id": thread_id, "sender": "user", "message": question, "timestamp": now},
        {"thread_id": thread_id, "sender": "ai", "message": answer, "timestamp": now + timedelta(milliseconds=1)},
    ])
    db.chat_threads.update_one(
        {"thread_id": thread_id},
        {"$set": {"updated_at": now, "last_message": answer[:120]},
         "$setOnInsert": {"user_id": user_id, "title": question[:60], "created_at": now}},
        upsert=True,
    )


def list_threads(db: Database, user_id: str, limit: int = 30) -> list:
    return [
        {"thread_id": t["thread_id"], "title": t.get("title", ""), "last_message": t.get("last_message", ""),
         "updated_at": t["updated_at"].isoformat()}
        for t in db.chat_threads.find({"user_id": user_id}).sort("updated_at", -1).limit(limit)
    ]


def thread_messages(db: Database, thread_id: str) -> list:
    return [
        {"sender": m["sender"], "message": m["message"], "timestamp": m["timestamp"].isoformat()}
        for m in db.chat_history.find({"thread_id": thread_id}).sort("timestamp", 1)
    ]


def delete_thread(db: Database, user_id: str, thread_id: str) -> bool:
    if db.chat_threads.delete_one({"thread_id": thread_id, "user_id": user_id}).deleted_count:
        db.chat_history.delete_many({"thread_id": thread_id})
        return True
    return False
