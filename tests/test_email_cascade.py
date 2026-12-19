import logging
import smtplib
from unittest.mock import MagicMock, patch
import pytest

from backend.app.services.email_service import (
    BaseEmailService,
    DevelopmentEmailService,
    SMTPEmailService,
    CascadingEmailService,
    EmailDeliveryError,
    build_password_reset_url,
    get_email_service,
    is_email_configured,
    send_password_reset_email,
)


class MockFailingEmailService(BaseEmailService):
    def send_email(self, *args, **kwargs):
        raise ConnectionError("Upstream SMTP unreachable")

    def send_generic_email(self, *args, **kwargs):
        return {"status": "failed", "delivered": False, "email_sent": False, "mode": "mock_fail"}


class MockSuccessEmailService(BaseEmailService):
    def send_email(self, *args, **kwargs):
        return {"status": "sent", "delivered": True, "email_sent": True, "mode": "mock_success"}

    def send_generic_email(self, *args, **kwargs):
        return {"status": "sent", "delivered": True, "email_sent": True, "mode": "mock_success"}


def test_cascading_email_service_falls_back_on_failure():
    failing = MockFailingEmailService()
    success = MockSuccessEmailService()
    cascade = CascadingEmailService([failing, success])

    res = cascade.send_email(
        recipient_email="user@test.com",
        candidate_name="Alice",
        target_role="Software Engineer",
        current_streak=3,
        drill_title="System Design",
        drill_prompt="Design a rate limiter",
        primary_skill="System Design",
    )
    assert res["status"] == "sent"
    assert res["delivered"] is True
    assert res["mode"] == "mock_success"


def test_cascading_email_service_generic_email_fallback():
    failing = MockFailingEmailService()
    dev = DevelopmentEmailService()
    cascade = CascadingEmailService([failing, dev])

    res = cascade.send_generic_email(
        recipient_email="user@test.com",
        subject="Password Reset",
        html_body="<p>Reset token</p>",
    )
    assert res["recipient"] == "user@test.com"
    assert res["subject"] == "Password Reset"


def test_get_email_service_returns_active_service(monkeypatch):
    monkeypatch.setenv("EMAIL_PROVIDER", "development")
    svc = get_email_service()
    assert isinstance(svc, DevelopmentEmailService)
    assert is_email_configured() is False

    monkeypatch.setenv("EMAIL_PROVIDER", "smtp")
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USER", "sender@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "app-secret-123")
    monkeypatch.setenv("EMAIL_FROM", "sender@example.com")
    monkeypatch.setenv("SMTP_USE_TLS", "true")

    assert is_email_configured() is True
    smtp_svc = get_email_service()
    assert isinstance(smtp_svc, SMTPEmailService)


def test_send_password_reset_email_via_smtp_starttls_and_no_secret_logs(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("EMAIL_PROVIDER", "smtp")
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USER", "sender@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "super_secret_smtp_pw")
    monkeypatch.setenv("EMAIL_FROM", "sender@example.com")
    monkeypatch.setenv("SMTP_USE_TLS", "true")
    monkeypatch.setenv("FRONTEND_URL", "https://career.example.com")

    mock_server = MagicMock()
    mock_smtp_cm = MagicMock()
    mock_smtp_cm.__enter__.return_value = mock_server

    raw_token = "tok_secret_reset_token_abcdef123456"
    with patch("backend.app.services.email_service.smtplib.SMTP", return_value=mock_smtp_cm) as smtp_cls:
        send_password_reset_email(
            recipient_email="candidate@example.org",
            reset_token=raw_token,
            candidate_name="Alice",
        )

    smtp_cls.assert_called_once_with("smtp.gmail.com", 587, timeout=12)
    mock_server.ehlo.assert_called()
    mock_server.starttls.assert_called_once()
    mock_server.login.assert_called_once_with("sender@example.com", "super_secret_smtp_pw")
    mock_server.sendmail.assert_called_once()
    sent_args = mock_server.sendmail.call_args[0]
    assert sent_args[0] == "sender@example.com"
    assert sent_args[1] == ["candidate@example.org"]

    import email as stdlib_email
    parsed_msg = stdlib_email.message_from_string(sent_args[2])
    decoded_parts = [
        part.get_payload(decode=True).decode("utf-8", errors="replace")
        for part in parsed_msg.walk()
        if part.get_content_maintype() == "text"
    ]
    combined_body = "\n".join(decoded_parts)
    assert raw_token in combined_body
    assert build_password_reset_url(raw_token) in combined_body

    logs = "\n".join(r.getMessage() for r in caplog.records)
    assert raw_token not in logs
    assert "super_secret_smtp_pw" not in logs


def test_send_password_reset_email_via_smtp_ssl_port_465(monkeypatch):
    monkeypatch.setenv("EMAIL_PROVIDER", "smtp")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_PORT", "465")
    monkeypatch.setenv("SMTP_USER", "ssl@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "ssl_secret")
    monkeypatch.setenv("EMAIL_FROM", "ssl@example.com")
    monkeypatch.setenv("SMTP_USE_TLS", "false")

    mock_server = MagicMock()
    mock_ssl_cm = MagicMock()
    mock_ssl_cm.__enter__.return_value = mock_server

    with patch("backend.app.services.email_service.smtplib.SMTP_SSL", return_value=mock_ssl_cm) as ssl_cls:
        send_password_reset_email("user@example.org", "reset_ssl_token_123456")

    ssl_cls.assert_called_once_with("smtp.example.com", 465, timeout=12)
    mock_server.login.assert_called_once_with("ssl@example.com", "ssl_secret")
    mock_server.sendmail.assert_called_once()


def test_send_password_reset_email_raises_on_unconfigured_or_smtp_error(monkeypatch):
    monkeypatch.setenv("EMAIL_PROVIDER", "development")
    with pytest.raises(EmailDeliveryError):
        send_password_reset_email("user@example.org", "tok_1234567890")

    monkeypatch.setenv("EMAIL_PROVIDER", "smtp")
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("EMAIL_FROM", "sender@example.com")
    with patch("backend.app.services.email_service.smtplib.SMTP", side_effect=smtplib.SMTPException("Auth error")):
        with pytest.raises(EmailDeliveryError):
            send_password_reset_email("user@example.org", "tok_1234567890")
