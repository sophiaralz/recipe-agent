from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
import os


DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "sqlite+aiosqlite:///./recipe.db",
)

engine = create_async_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


# 1. AsyncSessionLocal() creates a fresh database session for this request
# 2. async with ... as session gives it the local name session and ensures it gets closed afterward
# 3. yield session temporarily hands that session to FastAPI. FastAPI gives it to the route as db, lets the route do its database work, 
# then resumes get_db() so the session can close 
# In summary, it basically makes a temporary database helper, lends it to the route, then cleans it up when the route is done
async def get_db():
    async with AsyncSessionLocal() as session:
        yield session


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    yield

    await engine.dispose()
