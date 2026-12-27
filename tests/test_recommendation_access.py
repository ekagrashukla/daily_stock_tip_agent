import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from streamlit.testing.v1 import AppTest


class RecommendationAccessTests(unittest.TestCase):
    def setUp(self):
        client = MagicMock()
        client.__getitem__.return_value.__getitem__.return_value.count_documents.return_value = 1
        self.patches = [
            patch.dict("os.environ", {"MONGODB_URI": "mongodb://localhost/test"}),
            patch("pymongo.MongoClient", return_value=client),
            patch("streamlit_js_eval.streamlit_js_eval", return_value=None),
            patch("streamlit_autorefresh.st_autorefresh", return_value=0),
        ]
        for active_patch in self.patches:
            active_patch.start()
            self.addCleanup(active_patch.stop)
        self.app = AppTest.from_file(
            str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20
        ).run()

    def open_recommendation(self):
        next(button for button in self.app.button if button.label == "Stock Recommendation").click().run()

    def test_signed_out_user_is_prompted_to_log_in(self):
        self.open_recommendation()
        self.assertIn(
            "Log in or sign up to generate a stock recommendation.",
            [message.value for message in self.app.info],
        )
        self.assertNotIn("Generate recommendation", [button.label for button in self.app.button])

    def test_signed_in_user_can_open_recommendation_form(self):
        self.app.session_state["auth_user"] = {
            "id": "1",
            "name": "Test",
            "email": "test@example.invalid",
        }
        self.app.run()
        self.open_recommendation()
        self.assertIn("Generate recommendation", [button.label for button in self.app.button])
        self.assertFalse(self.app.exception)

    def test_stale_generation_dialog_requires_login(self):
        self.app.session_state["active_dialog"] = "generation"
        self.app.run()
        self.assertIn(
            "Log in or sign up to generate a stock recommendation.",
            [message.value for message in self.app.info],
        )
        self.assertNotIn("Generate recommendation", [button.label for button in self.app.button])


if __name__ == "__main__":
    unittest.main()
