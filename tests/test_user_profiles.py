import unittest
from unittest.mock import MagicMock

from bson import ObjectId

import user_profiles


class UserProfileTests(unittest.TestCase):
    def setUp(self):
        self.user_id = ObjectId()
        self.users = MagicMock()
        self.users.update_one.return_value.matched_count = 1
        self.database = {"users": self.users}

    def test_existing_account_gets_defaults(self):
        user = user_profiles.public_user(
            {"_id": self.user_id, "name": "Test", "email": "test@example.invalid"}
        )
        self.assertEqual(user["avatar"], user_profiles.DEFAULT_AVATAR)
        self.assertEqual(user["location"], "")
        self.assertEqual(user["investment_interests"], [])

    def test_save_updates_only_profile_fields_and_loads_them(self):
        fields = user_profiles.save(self.database, str(self.user_id), " New Name ", " Paris ", ["ETFs", "Technology"], "🦊")
        self.users.update_one.assert_called_once_with({"_id": self.user_id}, {"$set": fields})
        self.assertEqual(fields, {
            "name": "New Name", "location": "Paris", "investment_interests": ["ETFs", "Technology"], "avatar": "🦊"
        })
        user = user_profiles.public_user({"_id": self.user_id, "email": "test@example.invalid", **fields})
        self.assertEqual(user["email"], "test@example.invalid")
        self.assertEqual(user["avatar"], "🦊")
        self.assertEqual(user["investment_interests"], ["ETFs", "Technology"])

    def test_existing_free_text_is_preserved_as_one_interest(self):
        user = user_profiles.public_user(
            {"_id": self.user_id, "email": "test@example.invalid", "investment_interests": " ETFs, bonds "}
        )
        self.assertEqual(user["investment_interests"], ["ETFs, bonds"])
        self.assertEqual(user_profiles.normalize_interests(" "), [])

    def test_invalid_input_never_writes(self):
        for name, location, interests, avatar in (
            (" ", "", [], "👤"),
            ("x" * 81, "", [], "👤"),
            ("Test", "x" * 101, [], "👤"),
            ("Test", "", ["x" * 201], "👤"),
            ("Test", "", [""], "👤"),
            ("Test", "", [], None),
            ("Test", "", [], "not-an-avatar"),
        ):
            with self.subTest(name=name, avatar=avatar), self.assertRaises(ValueError):
                user_profiles.save(self.database, str(self.user_id), name, location, interests, avatar)
        with self.assertRaises(RuntimeError):
            user_profiles.save(self.database, "invalid", "Test", "", [], "👤")
        self.users.update_one.assert_not_called()

    def test_missing_account_and_database_failure_are_reported(self):
        self.users.update_one.return_value.matched_count = 0
        with self.assertRaisesRegex(RuntimeError, "no longer exists"):
            user_profiles.save(self.database, str(self.user_id), "Test", "", [], "👤")
        self.users.update_one.side_effect = RuntimeError("database unavailable")
        with self.assertRaisesRegex(RuntimeError, "database unavailable"):
            user_profiles.save(self.database, str(self.user_id), "Test", "", [], "👤")


if __name__ == "__main__":
    unittest.main()
