import base64
import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from bson import ObjectId
from streamlit.testing.v1 import AppTest

from recommendation_quota import QuotaStatus


class RecommendationAccessTests(unittest.TestCase):
    def setUp(self):
        client = MagicMock()
        self.client = client
        client.__getitem__.return_value.__getitem__.return_value.count_documents.return_value = 1
        self.patches = [
            patch.dict("os.environ", {"MONGODB_URI": f"mongodb://localhost/{self._testMethodName}"}),
            patch("pymongo.MongoClient", return_value=client),
            patch("streamlit_js_eval.streamlit_js_eval", return_value=None),
            patch("auth_sessions.load_user", side_effect=lambda *_: self.app.session_state["auth_user"]),
            patch("auth_sessions.create", return_value="a" * 43),
            patch("recommendation_quota.get_status", return_value=QuotaStatus(3, None, 0)),
        ]
        for active_patch in self.patches:
            active_patch.start()
            self.addCleanup(active_patch.stop)
        self.app = AppTest.from_file(
            str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20
        ).run()
        self.app.session_state["auth_session_hash"] = "test-session"

    def open_recommendation(self):
        next(button for button in self.app.button if button.label == "Stock Recommendation").click().run()

    def test_ai_features_show_icon_and_coming_soon_remains_locked(self):
        recommendation = next(button for button in self.app.button if button.label == "Stock Recommendation")
        qa = next(button for button in self.app.button if "AI Stocks Q&A" in button.label)
        self.assertEqual(recommendation.proto.icon, "✨")
        self.assertIn("✨", qa.label)
        self.assertEqual(qa.proto.icon, "🔒")
        self.assertTrue(qa.disabled)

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

    def test_support_popup_is_static_and_includes_downloadable_qr(self):
        support = next(element.value for element in self.app.get("html") if 'class="qosh-support-dialog"' in element.value)
        self.assertIn('class="qosh-support-trigger"', support)
        qr_file = Path(__file__).resolve().parents[1] / "assets" / "qr.jpg"
        qr_data = base64.b64encode(qr_file.read_bytes()).decode("ascii")
        self.assertIn(f'src="data:image/jpeg;base64,{qr_data}"', support)
        self.assertIn('download="qosh-support-qr.jpg"', support)
        self.assertNotIn("Support us", [button.label for button in self.app.button])

    def test_disclaimer_popup_is_static_and_preserves_its_content(self):
        disclaimer = next(
            element.value for element in self.app.get("html") if 'class="qosh-disclaimer-dialog"' in element.value
        )
        self.assertIn('class="qosh-disclaimer-trigger"', disclaimer)
        self.assertIn("not a SEBI-regulated entity", disclaimer)
        self.assertIn("do not constitute investment advice", disclaimer)
        self.assertIn("SEBI-registered adviser", disclaimer)
        self.assertNotIn("⚠️ Disclaimer", [button.label for button in self.app.button])

    def test_account_menu_opens_and_closes_on_each_click(self):
        self.app.session_state["auth_user"] = {
            "id": "1",
            "name": "Test",
            "email": "test@example.invalid",
        }
        self.app.run()
        next(button for button in self.app.button if button.label == "Hi, Test").click().run()
        labels = [button.label for button in self.app.button]
        self.assertLess(labels.index("Logout"), labels.index("Profile"))
        profile = next(button for button in self.app.button if button.label == "Profile")
        self.assertFalse(profile.disabled)
        self.assertFalse(profile.proto.icon)
        purchase = next(button for button in self.app.button if button.label == "Purchase key (3/3)")
        self.assertLess(labels.index("Profile"), labels.index(purchase.label))
        self.assertTrue(purchase.disabled)
        self.assertEqual(purchase.proto.icon, "🔑")
        self.assertEqual(purchase.proto.help, "Key purchases are under development.")
        next(button for button in self.app.button if button.label == "Hi, Test").click().run()
        self.assertNotIn("Logout", [button.label for button in self.app.button])
        self.assertNotIn("Profile", [button.label for button in self.app.button])
        self.assertNotIn("Purchase key (3/3)", [button.label for button in self.app.button])
        next(button for button in self.app.button if button.label == "Hi, Test").click().run()
        next(button for button in self.app.button if button.label == "Logout").click().run()
        self.assertIn("Login / Sign Up", [button.label for button in self.app.button])
        self.assertFalse(self.app.exception)

    def test_purchase_key_count_refreshes_when_menu_opens(self):
        self.app.session_state["auth_user"] = {
            "id": "1", "name": "Test", "email": "test@example.invalid"
        }
        self.app.run()
        with patch("recommendation_quota.get_status", return_value=QuotaStatus(2, None, 0)) as get_status:
            next(button for button in self.app.button if button.label == "Hi, Test").click().run()
        self.assertIn("Purchase key (2/3)", [button.label for button in self.app.button])
        self.assertEqual(get_status.call_args.args[1], "1")

    def open_profile(self, interests=None):
        self.app.session_state["auth_user"] = {
            "id": str(ObjectId()), "name": "Test", "email": "test@example.invalid"
        }
        if interests is not None:
            self.app.session_state["auth_user"]["investment_interests"] = interests
        self.app.run()
        next(button for button in self.app.button if button.label == "Hi, Test").click().run()
        next(button for button in self.app.button if button.label == "Profile").click().run()

    def test_profile_saves_and_updates_account_menu(self):
        self.open_profile()
        interest_pills = next(
            group for group in self.app.get("button_group") if group.proto.label == "Investment interests"
        )
        self.assertIn("Technology", [option.content for option in interest_pills.proto.options])
        self.assertIn("ETFs", [option.content for option in interest_pills.proto.options])
        self.assertTrue(self.app.text_input(key="profile_email").disabled)
        self.assertEqual(self.app.text_input(key="profile_email").value, "test@example.invalid")
        users = self.client.__getitem__.return_value.__getitem__.return_value
        users.update_one.return_value.matched_count = 1
        self.app.text_input(key="profile_name").set_value("New Name")
        self.app.text_input(key="profile_location").set_value("Paris")
        self.app.session_state["profile_interests"] = ["ETFs", "Technology"]
        self.app.session_state["profile_avatar"] = "🦊"
        next(button for button in self.app.button if button.label == "Save profile").click().run()
        self.assertFalse(self.app.exception)
        self.assertEqual(self.app.session_state["auth_user"]["avatar"], "🦊")
        self.assertEqual(next(button for button in self.app.button if button.label == "Hi, New Name").proto.icon, "🦊")
        self.assertEqual(self.app.session_state["auth_user"]["email"], "test@example.invalid")
        self.assertEqual(self.app.session_state["auth_user"]["investment_interests"], ["ETFs", "Technology"])
        profile_update = next(
            call.args[1]["$set"] for call in users.update_one.call_args_list
            if "investment_interests" in call.args[1].get("$set", {})
        )
        self.assertEqual(profile_update["investment_interests"], ["ETFs", "Technology"])
        self.assertNotIn("email", profile_update)
        self.assertTrue(any(message.value == "Profile saved." for message in self.app.success))

    def test_existing_free_text_is_selectable_and_preserved(self):
        self.open_profile("Bonds and commodities")
        interest_pills = next(
            group for group in self.app.get("button_group") if group.proto.label == "Investment interests"
        )
        self.assertIn("Bonds and commodities", [option.content for option in interest_pills.proto.options])
        self.assertEqual(self.app.session_state["profile_interests"], ["Bonds and commodities"])
        users = self.client.__getitem__.return_value.__getitem__.return_value
        users.update_one.return_value.matched_count = 1
        self.app.session_state["profile_interests"] = ["Bonds and commodities", "Technology"]
        next(button for button in self.app.button if button.label == "Save profile").click().run()
        self.assertFalse(self.app.exception)
        self.assertEqual(
            self.app.session_state["auth_user"]["investment_interests"],
            ["Bonds and commodities", "Technology"],
        )

    def test_revoked_session_cannot_save_profile(self):
        self.open_profile()
        with patch("auth_sessions.load_user", return_value=None), patch("user_profiles.save") as save:
            next(button for button in self.app.button if button.label == "Save profile").click().run()
        save.assert_not_called()
        self.assertIn("Log in to edit your profile.", [message.value for message in self.app.info])
        self.assertNotIn("auth_user", self.app.session_state)

    def test_profile_save_failure_is_shown(self):
        self.open_profile()
        with patch("user_profiles.save", side_effect=RuntimeError("database unavailable")):
            next(button for button in self.app.button if button.label == "Save profile").click().run()
        self.assertTrue(any("database unavailable" in message.value for message in self.app.error))
        self.assertFalse(self.app.success)

    def test_profile_reopening_discards_unsaved_values(self):
        self.open_profile()
        self.app.text_input(key="profile_name").set_value("Unsaved")
        next(button for button in self.app.button if button.key == "minimize_profile").click().run()
        next(button for button in self.app.button if button.label == "Hi, Test").click().run()
        next(button for button in self.app.button if button.label == "Profile").click().run()
        self.assertEqual(self.app.text_input(key="profile_name").value, "Test")

    def test_purchase_key_count_failure_is_reported(self):
        self.app.session_state["auth_user"] = {
            "id": "1", "name": "Test", "email": "test@example.invalid"
        }
        self.app.run()
        with patch("recommendation_quota.get_status", side_effect=RuntimeError("database unavailable")):
            next(button for button in self.app.button if button.label == "Hi, Test").click().run()
        self.assertIn("Purchase key (?/3)", [button.label for button in self.app.button])
        self.assertTrue(any("database unavailable" in error.value for error in self.app.error))

    def test_logout_ignores_stale_browser_restore_value(self):
        user = {"id": "1", "name": "Test", "email": "test@example.invalid"}
        self.app.session_state["auth_user"] = user
        with patch("streamlit_js_eval.streamlit_js_eval", return_value=json.dumps(user)):
            self.app.run()
            next(button for button in self.app.button if button.label == "Hi, Test").click().run()
            next(button for button in self.app.button if button.label == "Logout").click().run()
        self.assertIn("Login / Sign Up", [button.label for button in self.app.button])
        self.assertNotIn("Hi, Test", [button.label for button in self.app.button])

    def test_browser_user_data_cannot_restore_a_login(self):
        user = {"id": "1", "name": "Forged", "email": "forged@example.invalid"}
        with patch("streamlit_js_eval.streamlit_js_eval", return_value=json.dumps(user)):
            self.app.run()
        self.assertIn("Login / Sign Up", [button.label for button in self.app.button])
        self.assertNotIn("auth_user", self.app.session_state)

    def test_valid_session_token_restores_user(self):
        user = {"id": "1", "name": "Test", "email": "test@example.invalid"}
        with (
            patch("streamlit_js_eval.streamlit_js_eval", return_value="a" * 43),
            patch("auth_sessions.load_user", return_value=user),
        ):
            self.app.run()
        self.assertIn("Hi, Test", [button.label for button in self.app.button])

    def test_revoked_session_cannot_open_recommendation(self):
        self.app.session_state["auth_user"] = {
            "id": "1", "name": "Test", "email": "test@example.invalid"
        }
        self.app.run()
        with patch("auth_sessions.load_user", return_value=None):
            self.open_recommendation()
        self.assertFalse(any(button.label.startswith("Generate recommendation") for button in self.app.button))
        self.assertIn("Login", [button.label for button in self.app.button])

    def test_login_after_logout_clears_restore_block(self):
        self.app.session_state["auth_logged_out"] = True
        self.app.session_state["active_dialog"] = "auth"
        users = self.client.__getitem__.return_value.__getitem__.return_value
        users.find_one.return_value = {
            "_id": "1",
            "name": "Test",
            "email": "test@example.invalid",
            "avatar": "🦊",
            "location": "Paris",
            "password_hash": "$pbkdf2_sha256$600000$AA$AA",
        }
        self.app.run()
        self.app.text_input(key="login_email").set_value("test@example.invalid")
        self.app.text_input(key="login_password").set_value("test-password")
        with patch("hmac.compare_digest", return_value=True):
            next(button for button in self.app.button if button.label == "Login").click().run()
        self.assertIn("Hi, Test", [button.label for button in self.app.button])
        self.assertEqual(next(button for button in self.app.button if button.label == "Hi, Test").proto.icon, "🦊")
        self.assertEqual(self.app.session_state["auth_user"]["location"], "Paris")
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
        self.assertFalse(any(button.label.startswith("Generate recommendation") for button in self.app.button))

    def test_signed_in_user_can_open_recommendation_form(self):
        self.app.session_state["auth_user"] = {
            "id": "1",
            "name": "Test",
            "email": "test@example.invalid",
        }
        self.app.run()
        self.open_recommendation()
        submit = next(button for button in self.app.button if button.label.startswith("Generate recommendation"))
        self.assertEqual(submit.proto.icon, "✨")
        self.assertEqual(submit.label, "Generate recommendation · 🔑 3/3")
        self.assertFalse(self.app.exception)

    def test_limit_disables_generation_and_shows_remaining_keys(self):
        self.app.session_state["auth_user"] = {
            "id": "1", "name": "Test", "email": "test@example.invalid"
        }
        self.app.run()
        with patch("recommendation_quota.get_status", return_value=QuotaStatus(0, None, 3)):
            self.open_recommendation()
        submit = next(button for button in self.app.button if button.label.startswith("Generate recommendation"))
        self.assertTrue(submit.disabled)
        self.assertEqual(submit.label, "Generate recommendation · 🔑 0/3")
        self.assertTrue(any("0 of 3" in caption.value for caption in self.app.caption))

    def test_quota_failure_does_not_allow_generation(self):
        self.app.session_state["auth_user"] = {
            "id": "1", "name": "Test", "email": "test@example.invalid"
        }
        self.app.run()
        with patch("recommendation_quota.get_status", side_effect=RuntimeError("database unavailable")):
            self.open_recommendation()
        self.assertFalse(any(button.label.startswith("Generate recommendation") for button in self.app.button))
        self.assertTrue(any("database unavailable" in error.value for error in self.app.error))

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
        self.assertFalse(any(button.label.startswith("Generate recommendation") for button in self.app.button))


if __name__ == "__main__":
    unittest.main()
