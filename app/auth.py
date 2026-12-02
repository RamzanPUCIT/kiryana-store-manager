"""Owner login: bcrypt-hashed password, short-lived JWT, one reusable guard."""

import os
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import APIRouter, Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from . import db
from .errors import ApiError

router = APIRouter(prefix="/auth", tags=["auth"])
bearer = HTTPBearer(auto_error=False, description="access_token from POST /auth/login")
TOKEN_HOURS = 12


def _secret() -> str:
    secret = os.environ.get("JWT_SECRET", "")
    if len(secret) < 32:
        raise RuntimeError("Set JWT_SECRET (32+ characters) in .env")
    return secret


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def ensure_owner() -> None:
    """Create the shop owner's account from .env on first start."""
    username = os.environ.get("OWNER_USERNAME", "owner")
    password = os.environ.get("OWNER_PASSWORD", "")
    if not password:
        raise RuntimeError("Set OWNER_PASSWORD in .env")
    if not db.one("SELECT id FROM users WHERE username = ?", (username,)):
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                (username, hash_password(password)),
            )


class Login(BaseModel):
    username: str
    password: str


@router.post("/login")
def login(body: Login):
    user = db.one("SELECT * FROM users WHERE username = ?", (body.username.strip(),))
    if not user or not bcrypt.checkpw(body.password.encode(), user["password_hash"].encode()):
        raise ApiError(401, "Invalid username or password")
    exp = datetime.now(timezone.utc) + timedelta(hours=TOKEN_HOURS)
    token = jwt.encode({"sub": str(user["id"]), "name": user["username"], "exp": exp}, _secret(), algorithm="HS256")
    return {"access_token": token, "token_type": "bearer", "expires_in": TOKEN_HOURS * 3600}


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> dict:
    """Guard for every shop route: no token → 401, bad/expired token → 401."""
    if creds is None:
        raise ApiError(401, "Access token required")
    try:
        claims = jwt.decode(creds.credentials, _secret(), algorithms=["HS256"])
    except jwt.PyJWTError:
        raise ApiError(401, "Invalid or expired token")
    return {"id": int(claims["sub"]), "username": claims["name"]}
