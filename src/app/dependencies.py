"""
FastAPI dependency providers.
Singleton instances (DB client, ML model) are stored as module-level
variables and injected via FastAPI's Depends() mechanism.
"""
from __future__ import annotations
import logging
from typing import Optional
from fastapi import HTTPException
logger = logging.getLogger(__name__)
# ── Singleton holders (populated during app lifespan) ─────────────────────────
_db_instance: Optional[object] = None
_ml_model: Optional[object] = None
# ── Setters called from lifespan ───────────────────────────────────────────────
def set_db(instance) -> None:
    global _db_instance
    _db_instance = instance
def set_ml_model(model) -> None:
    global _ml_model
    _ml_model = model
# ── FastAPI Depends providers ──────────────────────────────────────────────────
def get_db():
    """Return the active CropPriceService instance."""
    if _db_instance is None:
        raise HTTPException(status_code=503, detail="Database service is unavailable.")
    return _db_instance
def get_ml_model():
    """Return the loaded Keras model (may be None if loading failed)."""
    return _ml_model


# ── Identity: logged-in user (Bearer token) or guest (X-Guest-Id) ─────────────
from dataclasses import dataclass
from fastapi import Header


@dataclass
class Identity:
    user: Optional[dict] = None
    guest_id: Optional[str] = None

    @property
    def user_id(self) -> Optional[str]:
        return str(self.user["_id"]) if self.user else None


def resolve_identity(token: Optional[str], guest_id: Optional[str]) -> Identity:
    """Shared by HTTP and WebSocket routes. A bad or expired token is a 401, not a silent guest."""
    from .services import account_service
    if token:
        user_id = account_service.decode_token(token)
        user = account_service.get_user(get_db().db, user_id) if user_id else None
        if not user:
            raise HTTPException(status_code=401, detail="Session expired. Please log in again.")
        return Identity(user=user)
    guest_id = (guest_id or "").strip()
    if not (8 <= len(guest_id) <= 64):
        raise HTTPException(status_code=400, detail="Missing X-Guest-Id header for guest access.")
    return Identity(guest_id=guest_id)


def _bearer(authorization: Optional[str]) -> Optional[str]:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip() or None
    return None


def get_identity(
    authorization: Optional[str] = Header(default=None),
    x_guest_id: Optional[str] = Header(default=None),
) -> Identity:
    return resolve_identity(_bearer(authorization), x_guest_id)


def get_current_user(authorization: Optional[str] = Header(default=None)) -> dict:
    token = _bearer(authorization)
    if not token:
        raise HTTPException(status_code=401, detail="Log in to use this feature.")
    return resolve_identity(token, None).user
