"""Argon2 passwords and opaque bearer tokens; only token hashes are stored."""
import hashlib
import secrets
from datetime import timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.config import get_settings
from backend.app.db import get_db
from backend.app.errors import AppError
from backend.app.models import LoginSession, Project, User, now

router = APIRouter(prefix="/api/v1/auth")
hasher = PasswordHasher()
DUMMY = hasher.hash("timing-equaliser")
bearer = HTTPBearer(auto_error=False)


class Credentials(BaseModel):
    username: str = Field(min_length=3, max_length=100)
    password: str = Field(min_length=10, max_length=200)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _aware(moment):  # SQLite drops the timezone
    return moment.replace(tzinfo=timezone.utc) if moment and not moment.tzinfo else moment


@router.post("/register", status_code=201)
def register(body: Credentials, db: Session = Depends(get_db)):
    first = db.scalar(select(User.id).limit(1)) is None
    if not first and not get_settings().allow_registration:
        raise AppError("REGISTRATION_CLOSED", "Registration is disabled.", 403)
    user = User(username=body.username.lower(), password_hash=hasher.hash(body.password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        raise AppError("USERNAME_TAKEN", "That username is taken.", 409)
    if first:  # projects made before accounts existed go to the first account
        db.execute(update(Project).where(Project.owner_id.is_(None)).values(owner_id=user.id))
    db.commit()
    return {"id": user.id, "username": user.username}


@router.post("/login")
def login(body: Credentials, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.username == body.username.lower()).with_for_update())
    if user and user.locked_until and _aware(user.locked_until) > now():
        raise AppError("TOO_MANY_ATTEMPTS", "Too many failed sign-ins. Try again later.", 429)
    try:
        hasher.verify(user.password_hash if user else DUMMY, body.password)
        valid = user is not None
    except VerifyMismatchError:
        valid = False
    if not valid:
        if user:
            user.failed_logins += 1
            if user.failed_logins >= 5:
                user.failed_logins, user.locked_until = 0, now() + timedelta(minutes=5)
            db.commit()
        raise AppError("INVALID_CREDENTIALS", "Wrong username or password.", 401)
    token = secrets.token_urlsafe(32)
    user.failed_logins = 0
    db.add(LoginSession(token_hash=_digest(token), user_id=user.id,
                        expires_at=now() + timedelta(hours=12)))
    db.commit()
    return {"token": token}


def authenticate(credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
                 db: Session = Depends(get_db)) -> str:
    record = db.get(LoginSession, _digest(credentials.credentials)) if credentials else None
    if record is None or _aware(record.expires_at) <= now():
        raise AppError("UNAUTHENTICATED", "Sign in to continue.", 401)
    db.info["user_id"] = record.user_id  # ownership checks read this
    return record.token_hash


@router.post("/logout", status_code=204)
def logout(token_hash: str = Depends(authenticate), db: Session = Depends(get_db)):
    db.delete(db.get(LoginSession, token_hash))
    db.commit()
