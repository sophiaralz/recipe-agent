from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from models import Household, User
import hashlib
import secrets

HASH_ITERATIONS = 600_000

# takes a password and returns a stored representation that can be later checked, without saving the original password
# 1. salt = secrets.token_hex(16) creates a random salt (a random value mixed into the hashing process).
# It helps ensure that even 2 identical passwords won't have identical stored hashes
# 2. password.encode("utf-8") and salt.encode("utf-8") turn text into bytes, which the hashing function needs
# 3. hashlib.pbkdf2_hmac(...) repeatedly processes the password and salt using SHA-256. It uses the number of rounds
# in HASH_ITERATIONS (600,000) to make guessing passwords costly
# 4. .hex() converts the resulting bytes into printable hexadecimal text
# 5. The return builds one string containing the algorithm name, round count, salt, and hash, separated by $. 
#    verify_password later splits this string and checks a typed password against it. 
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

# checks whether a password someone typed matches the stored password hash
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

# returns one user's Python object if it finds a matching row in the databse, or None if it doesn't
async def find_user(db: AsyncSession, email: str):
    result = await db.execute(
        select(User).where(User.email == email)
    )
    return result.scalar_one_or_none()


async def create_user(db: AsyncSession, email: str, password_hash: str):
    household = Household(name=f"Household for {email}")
    db.add(household)
    await db.flush()

    user = User(
        email=email,
        password_hash=password_hash,
        household_id=household.id
    )

    db.add(user)
    await db.commit()
    await db.refresh(user)

    return user