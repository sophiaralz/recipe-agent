from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from models import User
import hashlib
import secrets

HASH_ITERATIONS = 600_000

def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        HASH_ITERATIONS
    )

    return (
        f"pbkdf2_sha256"
        f"${HASH_ITERATIONS}"
        f"${salt}"
        f"${digest.hex()}"
    )

def verify_password(password: str, password_hash: str) -> bool:
    try:
        algorithm, iterations_text, salt, stored_digest = (
            password_hash.split("$", 3)
        )
        if algorithm != "pbkdf2_sha256":
            return False

        calculated_digest = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            int(iterations_text),
        ).hex()

        return secrets.compare_digest(
            calculated_digest,
            stored_digest
        )
    except (TypeError, ValueError):
        return False






async def find_user(db: AsyncSession, email: str):
    result = await db.execute(
        select(User).where(User.email == email)
    )
    return result.scalar_one_or_none()


async def create_user(db: AsyncSession, email: str, password_hash: str):
    user = User(
        email=email,
        password_hash=password_hash,
    )

    db.add(user)
    await db.commit()
    await db.refresh(user)

    return user