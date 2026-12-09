"""
Phase 4: user accounts.

signup/login -> password hashed with bcrypt -> a signed JWT is returned
every request -> `Authorization: Bearer <jwt>` -> get_current_user() checks the signature
roles        -> "user" or "admin"; require_admin() guards admin-only endpoints
quota        -> each user may start DAILY_REPORT_QUOTA research jobs per day
"""
import uuid
from datetime import datetime, timedelta, timezone
import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field
from app.pool import get_pool

ALGORITHM = "HS256"


class User(BaseModel):
    id: str
    email: str
    role: str = "user"


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


# ─── Passwords ────────────────────────────────────────────────────────────────

def hash_password(password: str) -> str:
    # bcrypt is slow on purpose and salts every hash, so stolen hashes are hard to crack
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode(), hashed.encode())


# ─── Tokens ───────────────────────────────────────────────────────────────────

def create_token(user: User, secret: str, hours: int) -> str:
    now = datetime.now(timezone.utc)
    claims = {"sub": user.id, "email": user.email, "role": user.role, "iat": now, "exp": now + timedelta(hours=hours)}
    return jwt.encode(claims, secret, algorithm=ALGORITHM)


def decode_token(token: str, secret: str) -> User:
    try:
        claims = jwt.decode(token, secret, algorithms=[ALGORITHM])  # also checks "exp"
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token.")
    return User(id=claims["sub"], email=claims["email"], role=claims.get("role", "user"))


# ─── Database ─────────────────────────────────────────────────────────────────

async def create_user(email: str, password: str, admin_emails: list[str]) -> User:
    role = "admin" if email.lower() in admin_emails else "user"
    user = User(id=str(uuid.uuid4()), email=email.lower(), role=role)
    async with get_pool().acquire() as conn:
        try:
            await conn.execute(
                "INSERT INTO users (id, email, password_hash, role) VALUES ($1, $2, $3, $4)",
                user.id, user.email, hash_password(password), user.role,
            )
        except Exception as e:
            if "unique" in str(e).lower():
                raise HTTPException(status_code=409, detail="An account with this email already exists.")
            raise
    return user


async def authenticate(email: str, password: str) -> User:
    async with get_pool().acquire() as conn:
        row = await conn.fetchrow("SELECT id, email, role, password_hash FROM users WHERE email = $1", email.lower())
    # Same error for "no such user" and "wrong password", so attackers can't discover emails
    if not row or not verify_password(password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="Wrong email or password.")
    return User(id=row["id"], email=row["email"], role=row["role"])


async def delete_user(user_id: str) -> None:
    async with get_pool().acquire() as conn:
        async with conn.transaction():
            await conn.execute("DELETE FROM reports WHERE user_id = $1", user_id)  # sources cascade
            await conn.execute("DELETE FROM users WHERE id = $1", user_id)


# ─── FastAPI dependencies ─────────────────────────────────────────────────────

async def get_current_user(request: Request) -> User:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Log in first.", headers={"WWW-Authenticate": "Bearer"})
    return decode_token(header[7:], request.app.state.config.jwt_secret)


async def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admins only.")
    return user


async def check_quota(redis, user: User, daily_limit: int) -> None:
    if user.role == "admin":
        return
    key = f"quota:{user.id}:{datetime.now(timezone.utc).date()}"
    used = await redis.incr(key)
    if used == 1:
        await redis.expire(key, 86400)
    if used > daily_limit:
        raise HTTPException(status_code=429, detail=f"Daily limit of {daily_limit} reports reached.")
