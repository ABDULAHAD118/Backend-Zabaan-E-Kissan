"""
Accounts and per-user history.

POST   /auth/signup                 – Create an account; emails a verification link (no token yet)
GET    /auth/verify?token=          – The link in that email; marks the email verified (HTML page)
POST   /auth/resend-verification    – Send the link again
POST   /auth/login                  – Email or phone + password -> token (verified accounts only)
GET    /auth/me                     – Current user
PATCH  /auth/me                     – Update name / country / state / city
GET    /auth/usage                  – Guest: used/limit per feature. User: unlimited
GET    /history/scans               – User's disease scans (newest first)
DELETE /history/scans               – Delete all of the user's scans
GET    /history/chats               – User's chat threads
GET    /history/chats/{thread_id}   – Messages in one thread
DELETE /history/chats/{thread_id}   – Delete one thread
"""
import html
from datetime import datetime, timedelta, timezone
from typing import Optional

from bson import ObjectId
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, EmailStr, Field
from pymongo.errors import DuplicateKeyError

from ..dependencies import Identity, get_current_user, get_db, get_identity
from ..services import account_service as acc
from ..services import geo_service as geo
from ..services.mail_service import send_verification_email

router = APIRouter(tags=["Accounts"])

RESEND_COOLDOWN = timedelta(seconds=60)


class SignupRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=60)
    email: EmailStr
    phone: str = Field(..., max_length=20)
    phone_country: str = Field("PK", min_length=2, max_length=2)
    password: str = Field(..., min_length=6, max_length=72)  # bcrypt ignores bytes past 72
    country: str = Field(..., min_length=2, max_length=2)
    state: str = Field("", max_length=10)
    city: str = Field("", max_length=80)


class LoginRequest(BaseModel):
    identifier: str = Field(..., max_length=120)  # email, or phone number
    phone_country: str = Field("PK", min_length=2, max_length=2)
    password: str = Field(..., max_length=72)


class ResendRequest(BaseModel):
    email: EmailStr


class ProfileUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=60)
    country: Optional[str] = Field(None, min_length=2, max_length=2)
    state: str = Field("", max_length=10)
    city: str = Field("", max_length=80)


def _auth_response(user: dict) -> dict:
    return {"token": acc.create_token(str(user["_id"])), "user": acc.public_user(user)}


def _location(country: str, state: str, city: str) -> dict:
    try:
        return geo.resolve_location(country, state, city)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


def _send_link(db, user: dict, tasks: BackgroundTasks) -> None:
    db.users.update_one({"_id": user["_id"]}, {"$set": {"verify_sent_at": datetime.now(timezone.utc)}})
    tasks.add_task(send_verification_email, user["email"], user.get("name", ""), acc.verify_link(str(user["_id"])))


@router.post("/auth/signup", status_code=201, summary="Create an account and email a verification link")
def signup(body: SignupRequest, tasks: BackgroundTasks):
    phone = acc.normalize_phone(body.phone, body.phone_country)
    if not phone:
        raise HTTPException(status_code=422, detail="Enter a valid mobile number for the selected country.")
    location = _location(body.country, body.state, body.city)
    email = acc.normalize_email(body.email)
    db = get_db().db
    try:
        user = acc.create_user(db, body.name, email, phone, body.password, location)
    except DuplicateKeyError as e:
        field = "email" if "email" in str(e.details or e) else "phone number"
        raise HTTPException(status_code=409, detail=f"An account with this {field} already exists. Log in instead.")
    _send_link(db, user, tasks)
    return {"verification_sent": True, "email": email}


_PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Zabaan-e-Kissan</title></head>
<body style="margin:0;font-family:Arial,sans-serif;background:#F7F5EF;color:#1b2a20;display:flex;min-height:100vh;align-items:center;justify-content:center">
<div style="max-width:420px;margin:24px;padding:32px 24px;background:#fff;border-radius:20px;text-align:center;box-shadow:0 4px 20px rgba(0,0,0,.06)">
<div style="font-size:48px">{icon}</div><h2 style="color:{color};margin:12px 0">{title}</h2>
<p style="color:#5b6b60;line-height:1.5">{body}</p></div></body></html>"""


def _page(ok: bool, title: str, body: str) -> HTMLResponse:
    return HTMLResponse(_PAGE.format(icon="✅" if ok else "⚠️", color="#1F6F43" if ok else "#B3261E",
                                     title=html.escape(title), body=html.escape(body)),
                        status_code=200 if ok else 400)


@router.get("/auth/verify", response_class=HTMLResponse, summary="Verification link target")
def verify_email(token: str = ""):
    user_id = acc.decode_token(token, purpose="verify")
    if not user_id:
        return _page(False, "Link expired or invalid", "Open the app and tap 'Resend email' to get a new link.")
    db = get_db().db
    if not db.users.find_one_and_update({"_id": ObjectId(user_id)}, {"$set": {"email_verified": True}}):
        return _page(False, "Account not found", "This account no longer exists. Sign up again in the app.")
    return _page(True, "Account verified", "Your account is ready. Go back to the Zabaan-e-Kissan app and log in.")


@router.post("/auth/resend-verification", summary="Email the verification link again")
def resend_verification(body: ResendRequest, tasks: BackgroundTasks):
    db = get_db().db
    user = db.users.find_one({"email": acc.normalize_email(body.email)})
    # Same answer whether or not the email exists, so this can't be used to probe for accounts
    if user and not user.get("email_verified"):
        sent_at = user.get("verify_sent_at")
        if sent_at and datetime.now(timezone.utc) - sent_at.replace(tzinfo=timezone.utc) < RESEND_COOLDOWN:
            raise HTTPException(status_code=429, detail="Please wait a minute before asking for another email.")
        _send_link(db, user, tasks)
    return {"sent": True}


@router.post("/auth/login", summary="Log in with email or phone and password")
def login(body: LoginRequest):
    db = get_db().db
    ident = body.identifier.strip()
    if "@" in ident:
        user = db.users.find_one({"email": acc.normalize_email(ident)})
    else:
        phone = acc.normalize_phone(ident, body.phone_country)
        user = db.users.find_one({"phone": phone}) if phone else None
    if not user or not acc.verify_password(body.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Wrong email/phone or password.")
    if not user.get("email_verified"):
        raise HTTPException(status_code=403, detail={
            "code": "email_unverified", "email": user.get("email", ""),
            "message": "Verify your email first. We sent you a link."})
    return _auth_response(user)


@router.get("/auth/me", summary="Current user")
def me(user: dict = Depends(get_current_user)):
    return acc.public_user(user)


@router.patch("/auth/me", summary="Update profile")
def update_me(body: ProfileUpdate, user: dict = Depends(get_current_user)):
    changes = {"name": body.name}
    if body.country:
        changes.update(_location(body.country, body.state, body.city))
    updated = acc.update_user(get_db().db, str(user["_id"]), changes)
    return acc.public_user(updated)


@router.get("/auth/usage", summary="Remaining free uses for guests")
def usage(identity: Identity = Depends(get_identity)):
    if identity.user:
        return {"guest": False, "usage": None}
    return {"guest": True, "usage": acc.guest_usage(get_db().db, identity.guest_id)}


@router.get("/history/scans", summary="My disease scans")
def my_scans(user: dict = Depends(get_current_user)):
    return {"scans": acc.list_scans(get_db().db, str(user["_id"]))}


@router.delete("/history/scans", summary="Delete all my scans")
def clear_my_scans(user: dict = Depends(get_current_user)):
    return {"deleted": acc.clear_scans(get_db().db, str(user["_id"]))}


@router.get("/history/chats", summary="My chat threads")
def my_threads(user: dict = Depends(get_current_user)):
    return {"threads": acc.list_threads(get_db().db, str(user["_id"]))}


@router.get("/history/chats/{thread_id}", summary="Messages in one of my threads")
def my_thread(thread_id: str, user: dict = Depends(get_current_user)):
    db = get_db().db
    if acc.thread_owner(db, thread_id) != str(user["_id"]):
        raise HTTPException(status_code=404, detail="Chat not found.")
    return {"thread_id": thread_id, "messages": acc.thread_messages(db, thread_id)}


@router.delete("/history/chats/{thread_id}", summary="Delete one of my threads")
def delete_my_thread(thread_id: str, user: dict = Depends(get_current_user)):
    if not acc.delete_thread(get_db().db, str(user["_id"]), thread_id):
        raise HTTPException(status_code=404, detail="Chat not found.")
    return {"deleted": True}
