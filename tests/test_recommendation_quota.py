import copy
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import recommendation_quota as quota
from streamlit.testing.v1 import AppTest


class QuotaCollection:
    def __init__(self):
        self.documents = {}
        self.lock = threading.Lock()

    def find_one(self, query):
        with self.lock:
            return copy.deepcopy(self.documents.get(query["_id"]))

    def update_one(self, query, update, upsert=False):
        with self.lock:
            document = self.documents.get(query["_id"])
            if document is None and upsert:
                self.documents[query["_id"]] = {
                    "_id": query["_id"], **copy.deepcopy(update["$setOnInsert"])
                }
                return SimpleNamespace(modified_count=0)
            if upsert:
                return SimpleNamespace(modified_count=0)
            if document is None or document["version"] != query["version"]:
                return SimpleNamespace(modified_count=0)
            document.update(copy.deepcopy(update["$set"]))
            document["version"] += update["$inc"]["version"]
            return SimpleNamespace(modified_count=1)


class RecommendationQuotaTests(unittest.TestCase):
    def setUp(self):
        self.database = {"recommendation_quotas": QuotaCollection()}
        self.now = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def test_three_successes_reset_together_after_first_success(self):
        first = self.now + timedelta(minutes=10)
        for offset in range(3):
            when = first + timedelta(minutes=offset)
            reservation = quota.reserve(self.database, "user", when)
            self.assertIsNotNone(reservation)
            quota.complete(self.database, "user", reservation, when)
        self.assertIsNone(quota.reserve(self.database, "user", first + timedelta(hours=23)))
        status = quota.get_status(self.database, "user", first + timedelta(hours=23))
        self.assertEqual(status.available, 0)
        self.assertEqual(status.reset_at, first + timedelta(hours=24))
        self.assertEqual(quota.get_status(self.database, "user", first + timedelta(hours=24)).available, 3)
        self.assertEqual(quota.get_status(self.database, "other", first).available, 3)

    def test_failed_or_expired_reservations_do_not_start_window(self):
        reservation = quota.reserve(self.database, "user", self.now)
        quota.cancel(self.database, "user", reservation, self.now + timedelta(seconds=1))
        self.assertEqual(quota.get_status(self.database, "user", self.now).available, 3)
        reservation = quota.reserve(self.database, "user", self.now)
        expired = self.now + quota.RESERVATION_LIFETIME
        self.assertEqual(quota.get_status(self.database, "user", expired).available, 3)
        self.assertIsNone(quota.get_status(self.database, "user", expired).reset_at)
        with self.assertRaisesRegex(RuntimeError, "expired"):
            quota.complete(self.database, "user", reservation, expired)

    def test_simultaneous_requests_cannot_reserve_more_than_three(self):
        with ThreadPoolExecutor(max_workers=12) as executor:
            reservations = list(executor.map(
                lambda _: quota.reserve(self.database, "user", self.now), range(12)
            ))
        self.assertEqual(sum(value is not None for value in reservations), 3)
        self.assertEqual(quota.get_status(self.database, "user", self.now).available, 0)
        quota.cancel(self.database, "user", next(value for value in reservations if value), self.now)
        self.assertIsNotNone(quota.reserve(self.database, "user", self.now))

    def test_completion_after_window_reset_counts_in_new_window(self):
        first = quota.reserve(self.database, "user", self.now)
        quota.complete(self.database, "user", first, self.now)
        later = self.now + timedelta(hours=24) - timedelta(minutes=1)
        pending = quota.reserve(self.database, "user", later)
        completed = self.now + timedelta(hours=24)
        status = quota.complete(self.database, "user", pending, completed)
        self.assertEqual(status.available, 2)
        self.assertEqual(status.reset_at, completed + timedelta(hours=24))


class RecommendationQuotaWorkflowTests(unittest.TestCase):
    def test_generation_failure_is_free_and_fourth_success_is_blocked(self):
        quota_collection = QuotaCollection()
        database = MagicMock()
        presence = MagicMock()
        presence.count_documents.return_value = 1
        database.__getitem__.side_effect = lambda name: (
            quota_collection if name == "recommendation_quotas" else presence
        )
        client = MagicMock()
        client.__getitem__.return_value = database
        user = {"id": "test-user", "name": "Test", "email": "test@example.invalid"}
        result = MagicMock()
        result.output.stock_name = "Example Holdings"
        result.output.description = "A test recommendation."
        result.output.model_dump.return_value = {
            "stock_name": "Example Holdings",
            "ticker": "EXAMPLE.NS",
            "description": "A test recommendation.",
        }

        def fake_get(url, **kwargs):
            response = MagicMock()
            if "/v1/finance/search" in url:
                response.json.return_value = {"quotes": [{
                    "symbol": "EXAMPLE.NS", "longname": "Example Holdings Limited",
                    "exchDisp": "NSE", "quoteType": "EQUITY",
                }]}
            elif "/v8/finance/chart/" in url:
                response.json.return_value = {"chart": {"result": [{
                    "timestamp": [1700000000, 1700086400],
                    "indicators": {"quote": [{"close": [100, 105]}]},
                    "meta": {"currency": "INR"},
                }]}}
            else:
                response.content = (
                    b"<rss><channel><item><title>Stocks rise today</title>"
                    b"<link>https://example.invalid/stock</link></item></channel></rss>"
                )
                response.text = ""
            return response

        with (
            patch.dict("os.environ", {"MONGODB_URI": "mongodb://localhost/test-quota-workflow",
                                      "SARVAM_API_KEY": "test-key",
                                      "SENDER_EMAIL": "sender@example.invalid",
                                      "SENDER_PASSWORD": "test-password"}),
            patch("pymongo.MongoClient", return_value=client),
            patch("streamlit_js_eval.streamlit_js_eval", return_value=None),
            patch("auth_sessions.load_user", return_value=user),
            patch("requests.get", side_effect=fake_get),
            patch("pydantic_ai.Agent.run_sync", side_effect=[RuntimeError("model failed"), result, result, result]) as run,
            patch("smtplib.SMTP"),
        ):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
            app.session_state["auth_user"] = user
            app.session_state["auth_session_hash"] = "test-session"
            app.run()
            next(button for button in app.button if button.label == "Stock Recommendation").click().run()
            submit = lambda: next(button for button in app.button if button.label.startswith("Generate recommendation"))
            self.assertEqual(submit().label, "Generate recommendation · 🔑 3/3")
            submit().click().run()
            self.assertTrue(any("model failed" in error.value for error in app.error))
            self.assertEqual(submit().label, "Generate recommendation · 🔑 3/3")
            self.assertEqual(quota.get_status({"recommendation_quotas": quota_collection}, user["id"]).available, 3)
            for remaining in (2, 1):
                submit().click().run()
                self.assertEqual(submit().label, f"Generate recommendation · 🔑 {remaining}/3")
            next(checkbox for checkbox in app.checkbox if checkbox.label == "Email this recommendation").check().run()
            submit().click().run()
            self.assertTrue(submit().disabled)
            self.assertEqual(submit().label, "Generate recommendation · 🔑 0/3")
            self.assertEqual(run.call_count, 4)
            self.assertTrue(any("0 of 3" in caption.value for caption in app.caption))
            self.assertTrue(any("accepted the email" in message.value for message in app.success))


if __name__ == "__main__":
    unittest.main()
