"""Offline validation only. These fixtures never open the configured database or mail host."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import HTTPException
from starlette.requests import Request
from config.settings import settings
from config.production import validate_production_settings, ProductionConfigError
from connectors.router import _verify_bridge
from connectors.whatsapp import bridge


class ReleaseConfigTests(unittest.TestCase):
    def setUp(self):
        values = dict(environment="production", auth_required=True, debug=False, allow_mock_whatsapp=False,
            jwt_secret="synthetic-fixture-for-production-check-0123456789", cookie_secure=True,
            cors_origins=["https://app.estateiq.invalid"], database_url="postgresql://db.invalid/fixture",
            allow_sqlite_in_production=False, email_provider="smtp", smtp_host="smtp.estateiq.invalid",
            smtp_username="bot", smtp_password="synthetic-mail-check-001", smtp_use_tls=True, smtp_use_ssl=False,
            email_from="test@estateiq.invalid", whatsapp_bridge_secret="synthetic-bridge-fixture-0123456789abcdef",
            whatsapp_access_token="", whatsapp_app_secret="")
        config = patch.multiple(settings, **values)
        config.start()
        self.addCleanup(config.stop)

    def test_config_validation(self):
        validate_production_settings()
        for field, bad in (("auth_required", False), ("debug", True), ("allow_mock_whatsapp", True), ("jwt_secret", "short"),
                ("cookie_secure", False), ("database_url", ""), ("database_url", "sqlite:///fixture.db"),
                ("cors_origins", ["*"]), ("cors_origins", ["http://site.invalid"]),
                ("cors_origins", ["https://site.invalid/path"]), ("smtp_password", ""),
                ("whatsapp_bridge_secret", ""), ("whatsapp_bridge_secret", "short")):
            with self.subTest(field=field), patch.object(settings, field, bad):
                with self.assertRaises(ProductionConfigError):
                    validate_production_settings()

    def test_bridge_rejects_missing_and_bad_secret_before_io(self):
        request = Request({"type": "http", "client": ("127.0.0.1", 1234)})
        with patch.object(settings, "whatsapp_bridge_secret", ""):
            with self.assertRaises(HTTPException) as denied:
                _verify_bridge(request, None)
            self.assertEqual(denied.exception.status_code, 503)
            with patch.object(bridge.httpx, "Client") as http:
                with self.assertRaises(bridge.WhatsAppBridgeError):
                    bridge._request("POST", "/test", autostart=True)
                http.assert_not_called()
        with patch.object(settings, "whatsapp_bridge_secret", "synthetic-bridge-fixture"):
            with self.assertRaises(HTTPException) as mismatch:
                _verify_bridge(request, "bad")
            self.assertEqual(mismatch.exception.status_code, 401)
            _verify_bridge(request, "synthetic-bridge-fixture")


if __name__ == "__main__":
    unittest.main()
