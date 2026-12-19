from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from models import User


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