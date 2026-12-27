import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from streamlit.testing.v1 import AppTest


class RecommendationAccessTests(unittest.TestCase):
    def setUp(self):
        client = MagicMock()
        self.client = client
        client.__getitem__.return_value.__getitem__.return_value.count_documents.return_value = 1
        self.patches = [
            patch.dict("os.environ", {"MONGODB_URI": f"mongodb://localhost/{self._testMethodName}"}),
            patch("pymongo.MongoClient", return_value=client),
            patch("streamlit_js_eval.streamlit_js_eval", return_value=None),
        ]
        for active_patch in self.patches:
            active_patch.start()
            self.addCleanup(active_patch.stop)
        self.app = AppTest.from_file(
            str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20
        ).run()

    def open_recommendation(self):
        next(button for button in self.app.button if button.label == "Stock Recommendation").click().run()

    def test_faq_navigation_is_a_same_page_link(self):
        self.assertTrue(
            any('href="#qosh-faq"' in element.value for element in self.app.get("html"))
        )
        self.assertNotIn("FAQ", [button.label for button in self.app.button])

    def test_about_navigation_is_a_same_page_link(self):
        self.assertTrue(
            any('href="#qosh-about"' in element.value for element in self.app.get("html"))
        )
        self.assertNotIn("About", [button.label for button in self.app.button])

    def test_account_menu_opens_and_closes_on_each_click(self):
        self.app.session_state["auth_user"] = {
            "id": "1",
            "name": "Test",
            "email": "test@example.invalid",
        }
        self.app.run()
        next(button for button in self.app.button if button.label == "Hi, Test").click().run()
        self.assertIn("Logout", [button.label for button in self.app.button])
        next(button for button in self.app.button if button.label == "Hi, Test").click().run()
        self.assertNotIn("Logout", [button.label for button in self.app.button])
        next(button for button in self.app.button if button.label == "Hi, Test").click().run()
        next(button for button in self.app.button if button.label == "Logout").click().run()
        self.assertIn("Login / Sign Up", [button.label for button in self.app.button])
        self.assertFalse(self.app.exception)

    def test_logout_ignores_stale_browser_restore_value(self):
        user = {"id": "1", "name": "Test", "email": "test@example.invalid"}
        self.app.session_state["auth_user"] = user
        with patch("streamlit_js_eval.streamlit_js_eval", return_value=json.dumps(user)):
            self.app.run()
            next(button for button in self.app.button if button.label == "Hi, Test").click().run()
            next(button for button in self.app.button if button.label == "Logout").click().run()
        self.assertIn("Login / Sign Up", [button.label for button in self.app.button])
        self.assertNotIn("Hi, Test", [button.label for button in self.app.button])

    def test_login_after_logout_clears_restore_block(self):
        self.app.session_state["auth_logged_out"] = True
        self.app.session_state["active_dialog"] = "auth"
        users = self.client.__getitem__.return_value.__getitem__.return_value
        users.find_one.return_value = {
            "_id": "1",
            "name": "Test",
            "email": "test@example.invalid",
            "password_hash": "$pbkdf2_sha256$600000$AA$AA",
        }
        self.app.run()
        self.app.text_input(key="login_email").set_value("test@example.invalid")
        self.app.text_input(key="login_password").set_value("test-password")
        with patch("hmac.compare_digest", return_value=True):
            next(button for button in self.app.button if button.label == "Login").click().run()
        self.assertIn("Hi, Test", [button.label for button in self.app.button])
        self.assertNotIn("auth_logged_out", self.app.session_state)

    def test_signup_after_logout_clears_restore_block(self):
        self.app.session_state["auth_logged_out"] = True
        self.app.session_state["active_dialog"] = "auth"
        self.app.run()
        self.app.text_input(key="signup_name").set_value("New User")
        self.app.text_input(key="signup_email").set_value("new@example.invalid")
        self.app.text_input(key="signup_password").set_value("test-password")
        self.app.text_input(key="signup_confirm").set_value("test-password")
        next(button for button in self.app.button if button.label == "Create account").click().run()
        self.assertIn("Hi, New User", [button.label for button in self.app.button])
        self.assertNotIn("auth_logged_out", self.app.session_state)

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

    def test_recipient_defaults_to_signed_in_user_not_previous_recipient(self):
        self.app.session_state["auth_user"] = {
            "id": "1",
            "name": "Test",
            "email": "test@example.invalid",
        }
        self.app.session_state["recipient_email"] = "previous@example.invalid"
        self.app.run()
        self.open_recommendation()
        next(checkbox for checkbox in self.app.checkbox if checkbox.label == "Email this recommendation").check().run()
        recipient = next(field for field in self.app.text_input if field.label == "Recipient email")
        self.assertEqual(recipient.value, "test@example.invalid")
        recipient.set_value("alternate@example.invalid").run()
        recipient = next(field for field in self.app.text_input if field.label == "Recipient email")
        self.assertEqual(recipient.value, "alternate@example.invalid")

    def test_recipient_updates_when_signed_in_user_changes(self):
        self.app.session_state["auth_user"] = {
            "id": "1",
            "name": "First",
            "email": "first@example.invalid",
        }
        self.app.run()
        self.open_recommendation()
        next(checkbox for checkbox in self.app.checkbox if checkbox.label == "Email this recommendation").check().run()
        self.app.session_state["auth_user"] = {
            "id": "2",
            "name": "Second",
            "email": "second@example.invalid",
        }
        self.app.run()
        recipient = next(field for field in self.app.text_input if field.label == "Recipient email")
        self.assertEqual(recipient.value, "second@example.invalid")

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
