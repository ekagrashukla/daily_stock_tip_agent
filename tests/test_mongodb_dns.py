import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import dns.resolver
from pymongo.errors import ConfigurationError
from streamlit.testing.v1 import AppTest


class MongoDBDnsTests(unittest.TestCase):
    def run_app(self):
        return AppTest.from_file(
            str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20
        ).run()

    def test_dns_timeout_refreshes_resolver_and_retries(self):
        error = ConfigurationError("DNS timed out")
        error.__cause__ = dns.resolver.LifetimeTimeout(timeout=5, errors=[])
        client = MagicMock()
        client.__getitem__.return_value.__getitem__.return_value.count_documents.return_value = 1
        with (
            patch.dict("os.environ", {"MONGODB_URI": "mongodb+srv://retry.example/test"}),
            patch("pymongo.MongoClient", side_effect=[error, client]) as constructor,
            patch("dns.resolver.reset_default_resolver") as reset_resolver,
            patch("streamlit_js_eval.streamlit_js_eval", return_value=None),
            patch("streamlit_autorefresh.st_autorefresh", return_value=0),
        ):
            app = self.run_app()
        self.assertEqual(constructor.call_count, 2)
        reset_resolver.assert_called_once()
        client.admin.command.assert_called_once_with("ping")
        self.assertFalse(app.error)
        self.assertFalse(app.exception)

    def test_other_configuration_errors_are_not_retried(self):
        with (
            patch.dict("os.environ", {"MONGODB_URI": "mongodb+srv://invalid.example/test"}),
            patch("pymongo.MongoClient", side_effect=ConfigurationError("Invalid configuration")) as constructor,
            patch("dns.resolver.reset_default_resolver") as reset_resolver,
            patch("streamlit_js_eval.streamlit_js_eval", return_value=None),
            patch("streamlit_autorefresh.st_autorefresh", return_value=0),
        ):
            app = self.run_app()
        constructor.assert_called_once()
        reset_resolver.assert_not_called()
        self.assertTrue(any("Invalid configuration" in error.value for error in app.error))
        self.assertFalse(app.exception)


if __name__ == "__main__":
    unittest.main()
