from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, ForeignKey, Integer, JSON, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base

class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        nullable=False,
        index=True,
    )

    password_hash: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    display_name: Mapped[Optional[str]] = mapped_column(
        String(100),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        default=datetime.utcnow,
        nullable=False,
    )

    fridge_items: Mapped[list["FridgeItem"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan"
    )

    household_id: Mapped[int] = mapped_column(ForeignKey("households.id"))


class FridgeItem(Base):
    __tablename__ = "fridge_items"
    id: Mapped[int] = mapped_column(primary_key = True)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )

    quantity: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1
    )

    user: Mapped["User"] = relationship(
        back_populates="fridge_items"
    )

    is_shared: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("0")
    )

class RecipeHistory(Base):
    __tablename__ = "recipe_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True
    )
    prompt: Mapped[str] = mapped_column(String(500))
    fridge_snapshot: Mapped[list] = mapped_column(JSON)
    recipes: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        default=datetime.utcnow
    )

class Household(Base):
    __tablename__ = "households"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)

class HouseholdInvite(Base):
    __tablename__ = "household_invites"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(
        ForeignKey("households.id"),
        nullable=False
    )
    created_by_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        nullable=False
    )

    # stores the hash of the invite code
    token_hash: Mapped[str] = mapped_column(
        String(64),
        unique=True,
        nullable=False
    )

    expires_at: Mapped[datetime] = mapped_column(nullable=False)

    # tells whether invite code has been used or not
    accepted_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)




    