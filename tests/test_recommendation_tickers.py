import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from streamlit.testing.v1 import AppTest


class RecommendationTickerTests(unittest.TestCase):
    def setUp(self):
        client = MagicMock()
        client.__getitem__.return_value.__getitem__.return_value.count_documents.return_value = 1
        self.patches = [
            patch.dict(
                "os.environ",
                {
                    "MONGODB_URI": "mongodb://localhost/test-tickers",
                    "SARVAM_API_KEY": "test-key",
                    "SENDER_EMAIL": "sender@example.invalid",
                    "SENDER_PASSWORD": "test-password",
                },
            ),
            patch("pymongo.MongoClient", return_value=client),
            patch("streamlit_js_eval.streamlit_js_eval", return_value=None),
        ]
        for active_patch in self.patches:
            active_patch.start()
            self.addCleanup(active_patch.stop)
        self.app = AppTest.from_file(
            str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20
        ).run()
        self.app.session_state["auth_user"] = {
            "id": "1",
            "name": "Test",
            "email": "test@example.invalid",
        }

    def response(self, quotes):
        def get(url, **kwargs):
            response = MagicMock()
            if "/v1/finance/search" in url:
                response.json.return_value = {"quotes": quotes}
            elif "/v8/finance/chart/" in url:
                response.json.return_value = {
                    "chart": {
                        "result": [{
                            "timestamp": [1700000000, 1700086400],
                            "indicators": {"quote": [{"close": [100, 105]}]},
                            "meta": {"currency": "INR"},
                        }]
                    }
                }
            else:
                response.content = (
                    b"<rss><channel><item><title>Indian stocks rise today</title>"
                    b"<link>https://example.invalid/stock</link></item></channel></rss>"
                )
                response.text = ""
            return response
        return get

    def open_recommendation(self):
        self.app.run()
        next(button for button in self.app.button if button.label == "Stock Recommendation").click().run()

    def test_existing_recommendation_uses_verified_ticker_for_chart(self):
        self.app.session_state["recommendation"] = {
            "stock_name": "Olectra Greentech",
            "ticker": "OLECTRAGREEN.NS",
            "description": "A test recommendation.",
        }
        self.app.session_state["recommendation_market"] = "India"
        quotes = [
            {"symbol": "OLECTRA.NS", "longname": "Olectra Greentech Limited", "exchDisp": "NSE", "quoteType": "EQUITY"},
            {"symbol": "OLECTRA.BO", "longname": "Olectra Greentech Limited", "exchDisp": "BSE", "quoteType": "EQUITY"},
        ]
        with patch("requests.get", side_effect=self.response(quotes)) as get:
            self.open_recommendation()
        chart_urls = [call.args[0] for call in get.call_args_list if "/v8/finance/chart/" in call.args[0]]
        self.assertTrue(chart_urls)
        self.assertTrue(all(url.endswith("/OLECTRA.NS") for url in chart_urls))
        self.assertEqual(self.app.session_state["recommendation"]["ticker"], "OLECTRA.NS")
        self.assertFalse(self.app.error)

    def test_ambiguous_search_does_not_guess_a_ticker(self):
        self.app.session_state["recommendation"] = {
            "stock_name": "Example Holdings",
            "ticker": "WRONG",
            "description": "A test recommendation.",
        }
        self.app.session_state["recommendation_market"] = "United States"
        self.app.session_state["selected_market"] = "United States"
        quotes = [
            {"symbol": "EX-A", "longname": "Example Holdings Inc.", "exchDisp": "NYSE", "quoteType": "EQUITY"},
            {"symbol": "EX-B", "longname": "Example Holdings Inc.", "exchDisp": "NYSE", "quoteType": "EQUITY"},
        ]
        with patch("requests.get", side_effect=self.response(quotes)) as get:
            self.open_recommendation()
        self.assertTrue(any("Could not uniquely verify" in warning.value for warning in self.app.warning))
        self.assertFalse(any("/v8/finance/chart/" in call.args[0] for call in get.call_args_list))

    def test_different_company_suffix_is_not_treated_as_same_issuer(self):
        self.app.session_state["recommendation"] = {
            "stock_name": "Helios Tech Inc",
            "ticker": "HELIOS.NS",
            "description": "A test recommendation.",
        }
        self.app.session_state["recommendation_market"] = "India"
        quotes = [
            {"symbol": "HELIOS.NS", "longname": "Helios Tech Limited", "exchDisp": "NSE", "quoteType": "EQUITY"},
        ]
        with patch("requests.get", side_effect=self.response(quotes)) as get:
            self.open_recommendation()
        self.assertTrue(any("Could not uniquely verify" in warning.value for warning in self.app.warning))
        self.assertFalse(any("/v8/finance/chart/" in call.args[0] for call in get.call_args_list))

    def test_generated_email_contains_verified_ticker(self):
        quotes = [
            {"symbol": "OLECTRA.NS", "longname": "Olectra Greentech Limited", "exchDisp": "NSE", "quoteType": "EQUITY"}
        ]
        result = MagicMock()
        result.output.stock_name = "Olectra Greentech"
        result.output.ticker = "OLECTRAGREEN.NS"
        result.output.description = "A test recommendation."
        result.output.model_dump.return_value = {
            "stock_name": result.output.stock_name,
            "ticker": result.output.ticker,
            "description": result.output.description,
        }
        with (
            patch("requests.get", side_effect=self.response(quotes)),
            patch("pydantic_ai.Agent.run_sync", return_value=result),
            patch("smtplib.SMTP") as smtp,
        ):
            self.open_recommendation()
            next(checkbox for checkbox in self.app.checkbox if checkbox.label == "Email this recommendation").check().run()
            next(button for button in self.app.button if button.label == "Generate recommendation").click().run()
        message = smtp.return_value.__enter__.return_value.sendmail.call_args.args[2]
        self.assertIn("Ticker: OLECTRA.NS", message)
        self.assertNotIn("OLECTRAGREEN.NS", message)
        self.assertFalse(self.app.error)

    def test_unmatched_company_is_not_emailed(self):
        quotes = [
            {"symbol": "OLECTRA.NS", "longname": "Different Company Limited", "exchDisp": "NSE", "quoteType": "EQUITY"}
        ]
        result = MagicMock()
        result.output.stock_name = "Unmatched Green Energy"
        result.output.description = "A test recommendation."
        result.output.model_dump.return_value = {
            "stock_name": result.output.stock_name,
            "ticker": "OLECTRA.NS",
            "description": result.output.description,
        }
        with (
            patch("requests.get", side_effect=self.response(quotes)),
            patch("pydantic_ai.Agent.run_sync", return_value=result),
            patch("smtplib.SMTP") as smtp,
        ):
            self.open_recommendation()
            next(checkbox for checkbox in self.app.checkbox if checkbox.label == "Email this recommendation").check().run()
            next(button for button in self.app.button if button.label == "Generate recommendation").click().run()
        smtp.assert_not_called()
        self.assertTrue(any("Could not uniquely verify" in error.value for error in self.app.error))


if __name__ == "__main__":
    unittest.main()
