"""End-to-end test suite for Meta WhatsApp Cloud API Connector & AI Agent Pipeline."""

from __future__ import annotations

import hashlib
import hmac
import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from auth.security import create_access_token
from connectors.whatsapp import crypto, webhook
from connectors.whatsapp.client import whatsapp_client
from connectors.whatsapp.crypto import TokenCryptoError, decrypt_secret, encrypt_secret
from connectors.whatsapp.webhook import parse_webhook_payload, verify_meta_signature
from db.base import init_db, open_session
from db.models import Membership, User, WhatsAppConnection, WhatsAppMessage, Workspace
from main import app


def setup_module():
    """Ensure database is initialised."""
    init_db()


def test_token_encryption_and_decryption():
    """Verify authenticated encryption at rest."""
    secret = "EAAG_permanent_meta_system_user_access_token_1234567890_abcdef"
    encrypted = encrypt_secret(secret)
    assert encrypted != secret
    assert isinstance(encrypted, str)

    decrypted = decrypt_secret(encrypted)
    assert decrypted == secret

    # Tamper test
    tampered = encrypted[:-4] + "AAAA"
    try:
        decrypt_secret(tampered)
        assert False, "Tampered ciphertext should raise TokenCryptoError"
    except TokenCryptoError:
        pass


def test_meta_webhook_signature_verification():
    """Verify X-Hub-Signature-256 HMAC-SHA256 verification."""
    app_secret = "meta_test_app_secret_998877"
    raw_payload = b'{"object":"whatsapp_business_account","entry":[]}'

    # Valid signature
    expected_digest = hmac.new(
        app_secret.encode("utf-8"), raw_payload, hashlib.sha256
    ).hexdigest()
    valid_header = f"sha256={expected_digest}"
    assert verify_meta_signature(raw_payload, valid_header, app_secret) is True

    # Bad signature
    assert verify_meta_signature(raw_payload, "sha256=wrong_signature", app_secret) is False

    # Missing header or secret
    assert verify_meta_signature(raw_payload, None, app_secret) is False
    assert verify_meta_signature(raw_payload, valid_header, "") is False


def test_meta_webhook_payload_parsing():
    """Verify parsing of inbound messages and delivery statuses."""
    payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "WABA_112233",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "+91 99999 88888",
                                "phone_number_id": "PNID_556677",
                            },
                            "contacts": [
                                {
                                    "profile": {"name": "Aakash Sharma"},
                                    "wa_id": "919876543210",
                                }
                            ],
                            "messages": [
                                {
                                    "from": "919876543210",
                                    "id": "wamid.HB_test_123",
                                    "timestamp": "1730000000",
                                    "text": {"body": "Baner mein 3BHK chahiye budget 95 lakh"},
                                    "type": "text",
                                }
                            ],
                            "statuses": [
                                {
                                    "id": "wamid.out_999",
                                    "status": "delivered",
                                    "timestamp": "1730000010",
                                    "recipient_id": "919876543210",
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }

    messages, statuses = parse_webhook_payload(payload)
    assert len(messages) == 1
    msg = messages[0]
    assert msg.message_id == "wamid.HB_test_123"
    assert msg.from_phone == "919876543210"
    assert msg.phone_number_id == "PNID_556677"
    assert msg.body == "Baner mein 3BHK chahiye budget 95 lakh"
    assert msg.contact_name == "Aakash Sharma"

    assert len(statuses) == 1
    st = statuses[0]
    assert st.message_id == "wamid.out_999"
    assert st.status == "delivered"


def test_whatsapp_end_to_end_flow():
    """Verify connect, status, webhook challenge, inbound processing, AI reply, and disconnect."""
    print("  [STEP 0] Initializing test workspace and user...")
    session = open_session()
    ws_id = "ws-wa-test-01"
    user_id = "user-wa-tester-01"

    try:
        # Create test workspace and user
        ws = session.get(Workspace, ws_id)
        if not ws:
            ws = Workspace(
                id=ws_id, name="Test Realty", slug="test-realty", industry="real_estate"
            )
            session.add(ws)

        u = session.get(User, user_id)
        if not u:
            u = User(
                id=user_id,
                email="wa.tester@pondo.dev",
                name="WA Tester",
                password_hash="scrypt:dummy",
            )
            session.add(u)
            mem = Membership(
                id="mem-wa-tester",
                workspace_id=ws_id,
                user_id=user_id,
                role="owner",
                status="active",
            )
            session.add(mem)

        # Clear any existing connection for this workspace
        existing = session.query(WhatsAppConnection).filter_by(workspace_id=ws_id).first()
        if existing:
            session.delete(existing)
        session.commit()
    finally:
        session.close()

    print("  [STEP 1] Testing /status when not configured...")
    token, _ = create_access_token(user_id=user_id, workspace_id=ws_id, role="owner")
    headers = {"Authorization": f"Bearer {token}"}

    with TestClient(app) as client:
        # 1. Status when not configured
        res = client.get("/api/connectors/whatsapp/status", headers=headers)
        assert res.status_code == 200
        assert res.json()["connected"] is False
        assert res.json()["status"] == "not_configured"

        # 2. Connect WhatsApp
        print("  [STEP 2] Testing /connect WhatsApp...")
        connect_payload = {
            "waba_id": "WABA_998877",
            "phone_number_id": "PHONE_998877",
            "access_token": "test_token_valid_meta_123",
            "verify_token": "pondo_custom_verify_token_456",
            "app_secret": "meta_app_secret_123",
        }
        res = client.post(
            "/api/connectors/whatsapp/connect", json=connect_payload, headers=headers
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["connected"] is True
        assert data["status"] == "connected"
        assert data["phone_number_id"] == "PHONE_998877"
        assert data["verify_token"] == "pondo_custom_verify_token_456"

        # Verify DB connection record and encryption
        session2 = open_session()
        try:
            conn = session2.query(WhatsAppConnection).filter_by(workspace_id=ws_id).first()
            assert conn is not None
            assert conn.phone_number_id == "PHONE_998877"
            assert conn.access_token_encrypted != "test_token_valid_meta_123"
            assert decrypt_secret(conn.access_token_encrypted) == "test_token_valid_meta_123"
        finally:
            session2.close()

        # 3. Webhook GET Challenge Verification (Meta Handshake)
        print("  [STEP 3] Testing Webhook GET challenge...")
        # Should succeed with matching verify token
        res = client.get(
            "/api/connectors/whatsapp/webhook",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "pondo_custom_verify_token_456",
                "hub.challenge": "1155992288",
            },
        )
        assert res.status_code == 200
        assert res.text == "1155992288"

        # Should fail with incorrect verify token
        res_fail = client.get(
            "/api/connectors/whatsapp/webhook",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "wrong_token",
                "hub.challenge": "1155992288",
            },
        )
        assert res_fail.status_code == 403

        # 4. Outbound Test Message
        print("  [STEP 4] Testing outbound test message...")
        test_msg_res = client.post(
            "/api/connectors/whatsapp/test-message",
            json={
                "to_phone": "+919876543210",
                "message": "Namaste! This is a test outbound message from PONDO.",
            },
            headers=headers,
        )
        assert test_msg_res.status_code == 200
        assert test_msg_res.json()["success"] is True

        # 5. Inbound Webhook Event with AI Agent Processing
        print("  [STEP 5] Testing inbound webhook message with AI Agent...")
        webhook_body = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "id": "WABA_998877",
                    "changes": [
                        {
                            "field": "messages",
                            "value": {
                                "messaging_product": "whatsapp",
                                "metadata": {
                                    "display_phone_number": "+91 99999 88888",
                                    "phone_number_id": "PHONE_998877",
                                },
                                "contacts": [
                                    {
                                        "profile": {"name": "Rohan Deshmukh"},
                                        "wa_id": "919822001122",
                                    }
                                ],
                                "messages": [
                                    {
                                        "from": "919822001122",
                                        "id": "wamid.test_inbound_001",
                                        "timestamp": "1730000100",
                                        "text": {"body": "Hinjewadi mein 2BHK dikhao under 70L"},
                                        "type": "text",
                                    }
                                ],
                            },
                        }
                    ],
                }
            ],
        }

        raw_bytes = json.dumps(webhook_body).encode("utf-8")
        sig = hmac.new(b"meta_app_secret_123", raw_bytes, hashlib.sha256).hexdigest()

        webhook_res = client.post(
            "/api/connectors/whatsapp/webhook",
            content=raw_bytes,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": f"sha256={sig}",
            },
        )
        assert webhook_res.status_code == 200
        assert webhook_res.json()["status"] == "ok"

        # Verify DB records: inbound message + AI response outbound message
        session3 = open_session()
        try:
            inbound_db = (
                session3.query(WhatsAppMessage)
                .filter_by(id="wamid.test_inbound_001")
                .first()
            )
            assert inbound_db is not None
            assert inbound_db.direction == "inbound"
            assert inbound_db.body == "Hinjewadi mein 2BHK dikhao under 70L"
            assert inbound_db.workspace_id == ws_id

            # Verify that an outbound message from the AI agent was created
            outbounds = (
                session3.query(WhatsAppMessage)
                .filter_by(workspace_id=ws_id, direction="outbound", to_phone="919822001122")
                .all()
            )
            assert len(outbounds) >= 1
            agent_reply = outbounds[-1]
            agent_reply_id = agent_reply.id
            assert agent_reply.status == "sent"
            assert len(agent_reply.body) > 10  # Contains real AI reply
        finally:
            session3.close()

        # 6. Idempotency test: duplicate message must be skipped
        print("  [STEP 6] Testing idempotency / deduplication...")
        dup_res = client.post(
            "/api/connectors/whatsapp/webhook",
            content=raw_bytes,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": f"sha256={sig}",
            },
        )
        assert dup_res.status_code == 200
        session4 = open_session()
        try:
            inbound_count = (
                session4.query(WhatsAppMessage)
                .filter_by(id="wamid.test_inbound_001")
                .count()
            )
            assert inbound_count == 1
        finally:
            session4.close()

        # 7. Delivery status callback
        print("  [STEP 7] Testing delivery status callback...")
        status_body = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "id": "WABA_998877",
                    "changes": [
                        {
                            "field": "messages",
                            "value": {
                                "messaging_product": "whatsapp",
                                "metadata": {"phone_number_id": "PHONE_998877"},
                                "statuses": [
                                    {
                                        "id": agent_reply_id,
                                        "status": "read",
                                        "timestamp": "1730000150",
                                        "recipient_id": "919822001122",
                                    }
                                ],
                            },
                        }
                    ],
                }
            ],
        }
        raw_status = json.dumps(status_body).encode("utf-8")
        sig_st = hmac.new(b"meta_app_secret_123", raw_status, hashlib.sha256).hexdigest()
        st_res = client.post(
            "/api/connectors/whatsapp/webhook",
            content=raw_status,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": f"sha256={sig_st}",
            },
        )
        assert st_res.status_code == 200

        session5 = open_session()
        try:
            db_status_check = session5.query(WhatsAppMessage).filter_by(id=agent_reply_id).first()
            assert db_status_check.status == "read"
        finally:
            session5.close()

        # 8. Disconnect
        print("  [STEP 8] Testing disconnect...")
        disc_res = client.post("/api/connectors/whatsapp/disconnect", headers=headers)
        assert disc_res.status_code == 200
        assert disc_res.json()["success"] is True

        stat_after = client.get("/api/connectors/whatsapp/status", headers=headers)
        assert stat_after.json()["connected"] is False
        assert stat_after.json()["status"] == "not_configured"

        print("\nALL WHATSAPP CONNECTOR & AI AGENT TESTS PASSED!")


if __name__ == "__main__":
    test_token_encryption_and_decryption()
    print("[PASS] Token encryption & decryption")
    test_meta_webhook_signature_verification()
    print("[PASS] Meta webhook signature verification")
    test_meta_webhook_payload_parsing()
    print("[PASS] Meta webhook payload parsing")
    test_whatsapp_end_to_end_flow()
    print("[PASS] End-to-end WhatsApp Flow with AI Agent")
