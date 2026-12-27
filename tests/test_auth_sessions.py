import unittest
from unittest.mock import MagicMock

from bson import ObjectId

import auth_sessions


class AuthSessionTests(unittest.TestCase):
    def setUp(self):
        self.sessions = MagicMock()
        self.users = MagicMock()
        self.database = {"auth_sessions": self.sessions, "users": self.users}
        self.user_id = str(ObjectId())

    def test_session_stores_only_token_hash_and_has_expiry(self):
        token = auth_sessions.create(self.database, {"id": self.user_id})
        record = self.sessions.insert_one.call_args.args[0]
        self.assertEqual(record["_id"], auth_sessions.token_hash(token))
        self.assertNotEqual(record["_id"], token)
        self.assertEqual(record["user_id"], self.user_id)
        self.assertIn("expires_at", record)
        self.sessions.create_index.assert_called_once_with("expires_at", expireAfterSeconds=0)

    def test_loads_account_only_for_valid_server_session(self):
        self.sessions.find_one.return_value = {"user_id": self.user_id}
        self.users.find_one.return_value = {
            "_id": ObjectId(self.user_id), "name": "Test", "email": "test@example.invalid"
        }
        user = auth_sessions.load_user(self.database, "session-hash")
        self.assertEqual(user["id"], self.user_id)
        self.assertEqual(user["avatar"], "👤")
        self.assertEqual(user["location"], "")
        session_query = self.sessions.find_one.call_args.args[0]
        self.assertIn("$gt", session_query["expires_at"])
        self.sessions.find_one.return_value = None
        self.assertIsNone(auth_sessions.load_user(self.database, "forged-hash"))

    def test_session_restores_saved_profile(self):
        self.sessions.find_one.return_value = {"user_id": self.user_id}
        self.users.find_one.return_value = {
            "_id": ObjectId(self.user_id), "name": "New Name", "email": "test@example.invalid",
            "avatar": "🦊", "location": "Paris", "investment_interests": "ETFs",
        }
        user = auth_sessions.load_user(self.database, "session-hash")
        self.assertEqual((user["avatar"], user["location"], user["investment_interests"]), ("🦊", "Paris", ["ETFs"]))

    def test_revocation_removes_server_session(self):
        auth_sessions.revoke(self.database, "session-hash")
        self.sessions.delete_one.assert_called_once_with({"_id": "session-hash"})


if __name__ == "__main__":
    unittest.main()
