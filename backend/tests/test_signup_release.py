"""Synthetic sign-up and email transport checks. No external SMTP server."""
from pathlib import Path
import smtplib
import sys
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from auth import email, registration, security, verification
from config.settings import settings
from db.base import Base
from db.models import User, Workspace, EmailVerification
from tools.check_email import _provider_hint


def test_pending_signup_replaces_password_and_invalidates_prior_code(tmp_path):
    engine = create_engine("sqlite:///" + (tmp_path / "signup.db").as_posix())
    Base.metadata.create_all(engine)
    address = "owner@example.org"
    try:
        with Session(engine) as db, patch.object(settings, "resend_cooldown_seconds", 0), \
                patch.object(email, "ensure_configured"), patch.object(email, "send_verification_code") as send, \
                patch.object(verification, "generate_code", side_effect=["123456", "987654"]):
            for name in ("First", "Second"):
                registration.start_signup(db, name=name, email=address, password=name + "-Example-2027!",
                                          workspace_name=name + " Team", ip_address="127.0.0.1")
            assert send.call_count == 2
            user = db.scalars(select(User)).one()
            assert user.name == "Second" and user.email_verified_at is None
            assert db.scalars(select(Workspace)).one().name == "Second Team"
            assert not security.verify_password(user.password_hash, "First-Example-2027!")[0]
            assert security.verify_password(user.password_hash, "Second-Example-2027!")[0]
            assert len(db.scalars(select(EmailVerification).filter_by(consumed_at=None)).all()) == 1
            with pytest.raises(verification.VerificationError):
                verification.verify_code(db, email=address, purpose="signup", code="123456")
            valid = verification.verify_code(db, email=address, purpose="signup", code="987654")
            assert valid.user_id == user.id
    finally:
        engine.dispose()


def test_starttls_before_login_and_diagnostics(caplog):
    smtp = email.SmtpConfig("smtp", "relay.invalid", 587, "mock-login", "mock-private-password",
                            True, False, "Synthetic <qa@example.org>", "qa@example.org")
    message = email._new_message(smtp, "owner@example.org", "Synthetic")
    with patch.object(smtplib, "SMTP") as transport:
        relay = transport.return_value.__enter__.return_value
        email._deliver(smtp, message)
        assert [c[0] for c in relay.method_calls] == ["ehlo", "starttls", "ehlo", "login", "send_message"]
        relay.login.side_effect = smtplib.SMTPAuthenticationError(535, b"mock-private-password")
        with pytest.raises(email.EmailDeliveryError) as error:
            email._deliver(smtp, message)
        assert relay.send_message.call_count == 1
        hint = _provider_hint(error.value)
        assert "535" in hint and "Brevo" in hint
        assert smtp.password not in caplog.text + str(error.value) + hint
