import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timedelta
from fastapi import HTTPException, Request

from database import ROOT, q

SECRETS_DIR = ROOT / ".secrets"
ADMIN_FILE = SECRETS_DIR / "admin.json"
COOKIE_NAME = "sg_admin_session"
SESSION_HOURS = 12


def _now_iso():
    return datetime.now().isoformat(timespec="seconds")


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _hash_password(password: str, salt: bytes | None = None) -> tuple[str, str]:
    raw_salt = salt if salt is not None else secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), raw_salt, 200_000)
    return raw_salt.hex(), digest.hex()


def is_admin_configured() -> bool:
    return bool(os.environ.get("SITEGUARD_ADMIN_PASSWORD")) or ADMIN_FILE.exists()


def set_admin_password(password: str):
    if not password or len(password) < 6:
        raise HTTPException(400, "Admin password must be at least 6 characters.")
    SECRETS_DIR.mkdir(parents=True, exist_ok=True)
    salt_hex, hash_hex = _hash_password(password)
    ADMIN_FILE.write_text(
        json.dumps({"salt": salt_hex, "hash": hash_hex, "updated_at": _now_iso()}),
        encoding="utf-8",
    )


def verify_admin_password(password: str) -> bool:
    env_pw = os.environ.get("SITEGUARD_ADMIN_PASSWORD")
    if env_pw:
        return hmac.compare_digest(password or "", env_pw)
    if not ADMIN_FILE.exists():
        return False
    try:
        data = json.loads(ADMIN_FILE.read_text(encoding="utf-8"))
        salt = bytes.fromhex(data["salt"])
        expected = data["hash"]
        _, got = _hash_password(password or "", salt)
        return hmac.compare_digest(got, expected)
    except Exception:
        return False


def create_admin_session() -> str:
    token = secrets.token_urlsafe(32)
    now = datetime.now()
    expires = now + timedelta(hours=SESSION_HOURS)
    q(
        "DELETE FROM admin_sessions WHERE expires_at < ?",
        (now.isoformat(timespec="seconds"),),
    )
    q(
        "INSERT INTO admin_sessions(token_hash, created_at, expires_at) VALUES(?,?,?)",
        (_hash_token(token), now.isoformat(timespec="seconds"), expires.isoformat(timespec="seconds")),
    )
    return token


def revoke_admin_session(token: str | None):
    if not token:
        return
    q("DELETE FROM admin_sessions WHERE token_hash=?", (_hash_token(token),))


def extract_token(request: Request) -> str | None:
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    header_token = request.headers.get("x-admin-token")
    if header_token:
        return header_token.strip()
    cookie_token = request.cookies.get(COOKIE_NAME)
    if cookie_token:
        return cookie_token.strip()
    return None


def is_request_authenticated(request: Request) -> bool:
    token = extract_token(request)
    if not token:
        return False
    env_token = os.environ.get("SITEGUARD_ADMIN_TOKEN")
    if env_token and hmac.compare_digest(token, env_token):
        return True
    rows = q(
        "SELECT expires_at FROM admin_sessions WHERE token_hash=?",
        (_hash_token(token),),
    )
    if not rows:
        return False
    if rows[0]["expires_at"] < _now_iso():
        revoke_admin_session(token)
        return False
    return True


def require_admin(request: Request):
    if not is_admin_configured():
        raise HTTPException(
            403,
            "Administrator account is not configured yet. Please complete admin setup first.",
        )
    if not is_request_authenticated(request):
        raise HTTPException(
            401,
            "Administrator authentication required to access employee biometric records.",
        )
    return True
