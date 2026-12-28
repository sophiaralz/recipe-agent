import unittest

from pydantic import ValidationError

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


if __name__ == "__main__":
    unittest.main()