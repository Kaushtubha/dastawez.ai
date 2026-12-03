import hashlib
import hmac
import base64
import json
import secrets
import time
from typing import Optional, Any
from fastapi import APIRouter, Depends, HTTPException, status, Header
from pydantic import BaseModel, Field
from app.config import settings

try:
    from sqlalchemy.orm import Session
    from app.db.metadata import (
        get_db,
        get_user_by_email,
        get_user_by_username,
        create_user,
        User
    )
except (ImportError, ModuleNotFoundError):
    Session = Any
    get_db = None
    get_user_by_email = None
    get_user_by_username = None
    create_user = None
    User = None

router = APIRouter()

# Hardened salted PBKDF2-HMAC-SHA256 & signed JWT/Token mechanism
def hash_password(password: str, salt: Optional[str] = None) -> str:
    """Hashes a plaintext password with a per-user cryptographic salt using PBKDF2-SHA256."""
    actual_salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        actual_salt.encode("utf-8"),
        200000
    ).hex()
    return f"pbkdf2_sha256${actual_salt}${digest}"


def verify_password(plain_password: str, hashed: str) -> bool:
    """Verifies plaintext password against salted PBKDF2 hashes and legacy hashes."""
    if not hashed or not plain_password:
        return False
    if hashed.startswith("pbkdf2_sha256$"):
        parts = hashed.split("$")
        if len(parts) != 3:
            return False
        _, salt, expected_digest = parts
        actual = hashlib.pbkdf2_hmac(
            "sha256",
            plain_password.encode("utf-8"),
            salt.encode("utf-8"),
            200000
        ).hex()
        return hmac.compare_digest(actual, expected_digest)

    # Legacy hash fallback for previously created accounts
    legacy_salt = settings.SECRET_KEY[:16].encode("utf-8")
    legacy_digest = hashlib.pbkdf2_hmac("sha256", plain_password.encode("utf-8"), legacy_salt, 100000).hex()
    return hmac.compare_digest(legacy_digest, hashed)

def create_access_token(user_id: int, email: str, username: str) -> str:
    payload = {
        "user_id": user_id,
        "email": email,
        "username": username,
        "exp": int(time.time()) + (86400 * 7) # 7 days
    }
    header = {"alg": "HS256", "typ": "JWT"}
    b64_header = base64.urlsafe_b64encode(json.dumps(header).encode()).decode().rstrip("=")
    b64_payload = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    sig = hmac.new(
        settings.SECRET_KEY.encode(),
        f"{b64_header}.{b64_payload}".encode(),
        hashlib.sha256
    ).digest()
    b64_sig = base64.urlsafe_b64encode(sig).decode().rstrip("=")
    return f"{b64_header}.{b64_payload}.{b64_sig}"

def decode_access_token(token: str) -> Optional[dict]:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return None
        b64_header, b64_payload, b64_sig = parts
        expected_sig = hmac.new(
            settings.SECRET_KEY.encode(),
            f"{b64_header}.{b64_payload}".encode(),
            hashlib.sha256
        ).digest()
        actual_sig = base64.urlsafe_b64decode(b64_sig + "==")
        if not hmac.compare_digest(expected_sig, actual_sig):
            return None
        payload_data = json.loads(base64.urlsafe_b64decode(b64_payload + "==").decode())
        if payload_data.get("exp", 0) < time.time():
            return None
        return payload_data
    except Exception:
        return None

# Pydantic Schemas
class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=64, description="Unique account username")
    email: str = Field(..., min_length=5, max_length=255, description="User email address")
    password: str = Field(..., min_length=6, max_length=128, description="Account password (min 6 chars)")

class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)

class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict

@router.post("/register", response_model=AuthResponse)
def register(req: RegisterRequest, db: Session = Depends(get_db)):
    if get_user_by_email(db, req.email):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered"
        )
    if get_user_by_username(db, req.username):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username already taken"
        )
    
    hashed = hash_password(req.password)
    user = create_user(db, req.username, req.email, hashed)
    token = create_access_token(user.id, user.email, user.username)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": user.to_dict()
    }

@router.post("/login", response_model=AuthResponse)
def login(req: LoginRequest, db: Session = Depends(get_db)):
    # Allow login by email or username
    user = get_user_by_email(db, req.email) or get_user_by_username(db, req.email)
    if not user or not verify_password(req.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials"
        )
    
    token = create_access_token(user.id, user.email, user.username)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": user.to_dict()
    }

@router.get("/me")
def get_current_user(authorization: Optional[str] = Header(None), db: Session = Depends(get_db)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Unauthorized")
    token = authorization.split(" ")[1]
    payload = decode_access_token(token)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    
    user = get_user_by_email(db, payload["email"])
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return {"user": user.to_dict()}

@router.post("/logout")
def logout():
    return {"message": "Logged out successfully"}
