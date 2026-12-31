import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from database import Base
from main import confirm_repayment, get_expenses, request_repayment_confirmation
from models import Expense, ExpenseShare, Household, Repayment, User
from schemas import FridgeItemCreate


class TestCostSplit(unittest.TestCase):
    def test_duplicate_participants_are_rejected(self):
        with self.assertRaises(ValidationError) as error:
            FridgeItemCreate(
                name="Milk",
                is_shared=True,
                cost_cents=500,
                participant_ids=[1, 1],
            )

        self.assertIn(
            "a participant can only be selected once",
            str(error.exception),
        )

    def test_unique_participants_are_accepted(self):
        item = FridgeItemCreate(
            name="Milk",
            is_shared=True,
            cost_cents=500,
            participant_ids=[1, 2],
        )

        self.assertEqual(item.participant_ids, [1, 2])


class TestExpenseResponse(unittest.IsolatedAsyncioTestCase):
    async def test_expenses_include_payer_and_participant_ids(self):
        request = SimpleNamespace(session={"user_id": 2})
        database = AsyncMock()
        database.get.return_value = SimpleNamespace(id=2, household_id=1)
        payer = SimpleNamespace(id=1, display_name="Alex", email="alex@example.com")
        participant = SimpleNamespace(id=2, display_name="Sam", email="sam@example.com")
        expense = SimpleNamespace(id=5, item_name="Milk", total_cents=1000)
        share = SimpleNamespace(id=7, expense_id=5, amount_cents=500)
        expense_result = Mock()
        expense_result.all.return_value = [(expense, payer)]
        share_result = Mock()
        share_result.all.return_value = [(share, participant, None)]
        database.execute.side_effect = [expense_result, share_result]

        result = await get_expenses(request, database)

        self.assertEqual(result, [{
            "id": 5,
            "item_name": "Milk",
            "total_cents": 1000,
            "paid_by": "Alex",
            "paid_by_user_id": 1,
            "shares": [{"id": 7, "name": "Sam", "user_id": 2, "amount_cents": 500,
                        "repayment_id": None, "confirmed_at": None}],
        }])


class TestExpenseHouseholdIsolation(unittest.IsolatedAsyncioTestCase):
    async def test_only_active_expenses_from_current_household_are_returned(self):
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            async with session_factory() as database:
                database.add_all([
                    Household(id=1, name="Home"),
                    Household(id=2, name="Other"),
                    User(id=1, email="alex@example.com", password_hash="test", household_id=1),
                    User(id=2, email="sam@example.com", password_hash="test", household_id=1),
                    User(id=3, email="other@example.com", password_hash="test", household_id=2),
                ])
                database.add_all([
                    Expense(id=1, household_id=1, paid_by_user_id=1, item_name="Milk", total_cents=1000),
                    Expense(id=2, household_id=1, paid_by_user_id=1, item_name="Cancelled", total_cents=1000, cancelled_at=datetime.utcnow()),
                    Expense(id=3, household_id=2, paid_by_user_id=3, item_name="Private", total_cents=1000),
                ])
                database.add_all([
                    ExpenseShare(id=1, expense_id=1, user_id=2, amount_cents=500),
                    ExpenseShare(expense_id=2, user_id=2, amount_cents=500),
                    ExpenseShare(expense_id=3, user_id=3, amount_cents=1000),
                ])
                await database.commit()

                result = await get_expenses(SimpleNamespace(session={"user_id": 2}), database)

                self.assertEqual([expense["item_name"] for expense in result], ["Milk"])
                self.assertEqual(result[0]["shares"][0]["amount_cents"], 500)
                self.assertIsNone(result[0]["shares"][0]["repayment_id"])

                repayment = Repayment(expense_share_id=1)
                database.add(repayment)
                await database.commit()
                result = await get_expenses(SimpleNamespace(session={"user_id": 2}), database)
                self.assertEqual(result[0]["shares"][0]["repayment_id"], repayment.id)
                self.assertIsNone(result[0]["shares"][0]["confirmed_at"])

                repayment.confirmed_at = datetime(2026, 1, 1)
                await database.commit()
                result = await get_expenses(SimpleNamespace(session={"user_id": 2}), database)
                self.assertEqual(result[0]["shares"][0]["confirmed_at"], datetime(2026, 1, 1))
        finally:
            await engine.dispose()

    async def test_repayment_requires_debtor_request_and_payer_confirmation(self):
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            async with session_factory() as database:
                database.add(Household(id=1, name="Home"))
                database.add_all([
                    User(id=1, email="alex@example.com", password_hash="test", household_id=1),
                    User(id=2, email="sam@example.com", password_hash="test", household_id=1),
                ])
                database.add(Expense(id=1, household_id=1, paid_by_user_id=1, item_name="Milk", total_cents=1000))
                database.add(ExpenseShare(id=1, expense_id=1, user_id=2, amount_cents=500))
                await database.commit()
                payer_request = SimpleNamespace(session={"user_id": 1})
                debtor_request = SimpleNamespace(session={"user_id": 2})

                with self.assertRaises(HTTPException) as error:
                    await request_repayment_confirmation(1, payer_request, database)
                self.assertEqual(error.exception.status_code, 403)

                repayment = await request_repayment_confirmation(1, debtor_request, database)
                pending = await get_expenses(debtor_request, database)
                self.assertEqual(pending[0]["shares"][0]["repayment_id"], repayment["id"])
                self.assertIsNone(pending[0]["shares"][0]["confirmed_at"])

                with self.assertRaises(HTTPException) as error:
                    await confirm_repayment(repayment["id"], debtor_request, database)
                self.assertEqual(error.exception.status_code, 403)

                await confirm_repayment(repayment["id"], payer_request, database)
                confirmed = await get_expenses(debtor_request, database)
                self.assertIsNotNone(confirmed[0]["shares"][0]["confirmed_at"])

                with self.assertRaises(HTTPException) as error:
                    await confirm_repayment(repayment["id"], payer_request, database)
                self.assertEqual(error.exception.status_code, 409)
        finally:
            await engine.dispose()


if __name__ == "__main__":
    unittest.main()