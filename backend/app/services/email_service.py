"""
Email Service & Transactional SMTP Dispatcher
AI Career Preparation Agent

ProtocolShield-aligned email delivery architecture using standard SMTP (TLS/SSL)
with safe Development Console fallback when SMTP is unconfigured in non-production.
Never logs raw reset tokens, credentials, or SMTP passwords.
"""

import html
import logging
import smtplib
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any, Dict, Optional
from urllib.parse import quote

from ..core.config import get_runtime_setting

logger = logging.getLogger("email_service")


class EmailDeliveryError(Exception):
    """Raised when SMTP email delivery is unconfigured or fails."""


def _resolve_smtp_config() -> Dict[str, Any]:
    """Resolves active SMTP configuration dynamically from runtime settings / environment."""
    provider = str(get_runtime_setting("EMAIL_PROVIDER", "EMAIL_PROVIDER", "EMAIL_MODE") or "").strip().lower()
    host = str(get_runtime_setting("SMTP_HOST", "SMTP_HOST") or "").strip()
    raw_port = get_runtime_setting("SMTP_PORT", "SMTP_PORT")
    try:
        port = int(str(raw_port).strip()) if raw_port is not None and str(raw_port).strip() else 587
    except (TypeError, ValueError):
        port = 587
    user = str(get_runtime_setting("SMTP_USER", "SMTP_USER") or "").strip()
    password = str(get_runtime_setting("SMTP_PASSWORD", "SMTP_PASSWORD") or "").strip()
    sender = str(
        get_runtime_setting("EMAIL_FROM", "EMAIL_FROM", "SMTP_FROM", "SMTP_USER") or ""
    ).strip()
    sender_name = str(
        get_runtime_setting("SMTP_SENDER_NAME", "SMTP_SENDER_NAME") or "AI Career Preparation Agent"
    ).strip() or "AI Career Preparation Agent"
    raw_tls = get_runtime_setting("SMTP_USE_TLS", "SMTP_USE_TLS")
    if isinstance(raw_tls, bool):
        use_tls = raw_tls
    elif raw_tls is None or str(raw_tls).strip() == "":
        use_tls = port != 465
    else:
        use_tls = str(raw_tls).strip().lower() in ("true", "1", "yes", "on")
    if port == 465 and raw_tls is None:
        use_tls = False

    return {
        "provider": provider,
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "sender": sender,
        "sender_name": sender_name,
        "use_tls": use_tls,
    }


def is_email_configured() -> bool:
    """
    Returns True only when SMTP email delivery is configured with host and sender address.
    Explicit EMAIL_PROVIDER/EMAIL_MODE='development' returns False.
    """
    cfg = _resolve_smtp_config()
    provider = cfg["provider"]
    if provider == "development":
        return False
    if provider and provider != "smtp":
        return False
    return bool(cfg["host"] and cfg["sender"])


def build_password_reset_url(reset_token: str, frontend_origin: str = "") -> str:
    """Builds a safe frontend password-reset deep link matching LoginPage (?reset_token=...)."""
    candidate_origin = (frontend_origin or "").strip().rstrip("/")
    if not (
        candidate_origin.startswith(("https://", "http://"))
        and not any(c in candidate_origin for c in ('"', "'", "<", ">", " "))
    ):
        candidate_origin = str(
            get_runtime_setting("FRONTEND_URL", "FRONTEND_URL") or "http://localhost:5173"
        ).strip().rstrip("/")
        if not candidate_origin.startswith(("https://", "http://")):
            candidate_origin = "http://localhost:5173"
    return f"{candidate_origin}/login?reset_token={quote(reset_token, safe='')}"


def build_password_reset_bodies(
    reset_token: str,
    candidate_name: str = "Candidate",
    frontend_origin: str = "",
    ttl_minutes: Optional[int] = None,
) -> tuple[str, str, str]:
    """Constructs subject, plain-text, and HTML bodies for password reset emails."""
    if ttl_minutes is None:
        raw_ttl = get_runtime_setting("PASSWORD_RESET_EXPIRE_MINUTES", "PASSWORD_RESET_EXPIRE_MINUTES")
        try:
            ttl_minutes = int(raw_ttl) if raw_ttl is not None else 30
        except (TypeError, ValueError):
            ttl_minutes = 30

    safe_name = html.escape(candidate_name or "Candidate")
    reset_url = build_password_reset_url(reset_token, frontend_origin=frontend_origin)
    escaped_url = html.escape(reset_url, quote=True)
    escaped_token = html.escape(reset_token)

    subject = "Reset Your AI Career Preparation Agent Password"
    plain_text = (
        f"Hello {candidate_name or 'Candidate'},\n\n"
        "We received a request to reset your AI Career Preparation Agent password.\n\n"
        f"Reset link (expires in {ttl_minutes} minutes):\n{reset_url}\n\n"
        f"Or enter this single-use verification token in the Reset Password modal:\n{reset_token}\n\n"
        "If you did not request this reset, you can safely ignore this email."
    )
    html_body = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 580px; margin: 0 auto; padding: 24px; background: #0F172A; color: #F8FAFC; border-radius: 16px;">
        <h2 style="color: #10B981; margin-bottom: 8px;">AI Career Preparation Agent</h2>
        <h3 style="color: #F8FAFC; margin-top: 0;">Password Reset Instructions</h3>
        <p style="color: #94A3B8; font-size: 14px; line-height: 1.6;">
            Hello {safe_name}, we received a request to reset your password. Click the button below or paste the single-use verification token into the Reset Password form within the next {ttl_minutes} minutes:
        </p>
        <p style="margin: 20px 0;">
            <a href="{escaped_url}" style="display: inline-block; background: #10B981; color: #FFFFFF; padding: 12px 20px; border-radius: 8px; text-decoration: none; font-weight: 600; font-size: 14px;">Reset Password Now</a>
        </p>
        <div style="margin: 20px 0; background: #1E293B; padding: 14px; border-radius: 8px; font-family: monospace; font-size: 12px; word-break: break-all; color: #38BDF8;">
            {escaped_token}
        </div>
        <p style="color: #64748B; font-size: 12px;">If you did not request this reset, you can safely ignore this email.</p>
    </div>
    """
    return subject, plain_text, html_body


class BaseEmailService(ABC):
    """Abstract base email service interface."""

    @abstractmethod
    def send_email(
        self,
        recipient_email: str,
        candidate_name: str,
        target_role: str,
        current_streak: int,
        drill_title: str,
        drill_prompt: str,
        primary_skill: str,
        subject: Optional[str] = None,
        cta_url: str = "http://localhost:5173/daily-challenge"
    ) -> Dict[str, Any]:
        pass

    def send_generic_email(
        self,
        recipient_email: str,
        subject: str,
        html_body: str,
        plain_text: Optional[str] = None
    ) -> Dict[str, Any]:
        """Sends a generic HTML/plain-text email."""
        pass

    def build_html_template(
        self,
        candidate_name: str,
        target_role: str,
        current_streak: int,
        drill_title: str,
        drill_prompt: str,
        primary_skill: str,
        cta_url: str = "http://localhost:5173/daily-challenge"
    ) -> str:
        """
        Builds a high-impact, branded responsive HTML email template.
        Matches the Purple + Cyan futuristic SaaS aesthetic.
        """
        import html as _html
        safe_candidate_name = _html.escape(str(candidate_name or "Candidate"), quote=True)
        safe_target_role = _html.escape(str(target_role or "Software Engineer"), quote=True)
        safe_drill_title = _html.escape(str(drill_title or "Daily Practice Drill"), quote=True)
        safe_drill_prompt = _html.escape(str(drill_prompt or ""), quote=True)
        safe_primary_skill = _html.escape(str(primary_skill or "Core Competency"), quote=True)
        raw_cta = str(cta_url or "http://localhost:5173/daily-challenge").strip()
        if not raw_cta.lower().startswith(("http://", "https://")):
            raw_cta = "http://localhost:5173/daily-challenge"
        safe_cta_url = _html.escape(raw_cta, quote=True)
        streak_badge = (
            f"🔥 {int(current_streak)}-Day Streak Active"
            if current_streak > 0
            else "🔥 Start Your Streak Today!"
        )

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Your Daily AI Career Preparation Drill</title>
</head>
<body style="margin: 0; padding: 0; background-color: #0B0C1E; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; color: #F8FAFC;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background-color: #0B0C1E; padding: 32px 12px;">
    <tr>
      <td align="center">
        <table role="presentation" width="600" cellspacing="0" cellpadding="0" style="max-width: 600px; width: 100%; background: linear-gradient(135deg, #191A3A 0%, #151630 100%); border: 1px solid #7C3AED; border-radius: 16px; overflow: hidden; box-shadow: 0 20px 40px rgba(0,0,0,0.6);">
          <tr>
            <td style="height: 4px; background: linear-gradient(90deg, #7C3AED, #06B6D4);"></td>
          </tr>
          <tr>
            <td style="padding: 28px 32px 20px; border-bottom: 1px solid rgba(124, 58, 237, 0.25);">
              <table role="presentation" width="100%">
                <tr>
                  <td>
                    <span style="font-size: 11px; font-weight: 800; letter-spacing: 1.5px; text-transform: uppercase; color: #06B6D4;">
                      AI CAREER PREPARATION AGENT
                    </span>
                    <h1 style="margin: 6px 0 0; font-size: 22px; font-weight: 900; color: #FFFFFF; letter-spacing: -0.5px;">
                      Daily Proactive Practice Drill 🎯
                    </h1>
                  </td>
                  <td align="right" valign="top">
                    <span style="display: inline-block; padding: 6px 12px; background: rgba(249, 115, 22, 0.15); border: 1px solid #F97316; border-radius: 9999px; font-size: 11px; font-weight: 700; color: #FDBA74;">
                      {streak_badge}
                    </span>
                  </td>
                </tr>
              </table>
            </td>
          </tr>
          <tr>
            <td style="padding: 28px 32px 16px;">
              <p style="margin: 0 0 14px; font-size: 15px; line-height: 1.6; color: #E2E8F0;">
                Hi <strong style="color: #FFFFFF;">{safe_candidate_name}</strong>,
              </p>
              <p style="margin: 0; font-size: 14px; line-height: 1.6; color: #94A3B8;">
                Your AI Career Coach noticed your daily career preparation is still pending for your target role: <strong style="color: #06B6D4;">{safe_target_role}</strong>. Completing one focused 5-minute drill today protects your consistency and strengthens high-yield competencies.
              </p>
            </td>
          </tr>
          <tr>
            <td style="padding: 0 32px 24px;">
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background: rgba(11, 12, 30, 0.7); border: 1px solid rgba(6, 182, 212, 0.35); border-radius: 12px; padding: 20px;">
                <tr>
                  <td>
                    <div style="font-size: 11px; font-weight: 800; text-transform: uppercase; letter-spacing: 1px; color: #A78BFA; margin-bottom: 6px;">
                      Targeted Focus: {safe_primary_skill}
                    </div>
                    <h2 style="margin: 0 0 10px; font-size: 16px; font-weight: 800; color: #FFFFFF;">
                      {safe_drill_title}
                    </h2>
                    <p style="margin: 0; font-size: 14px; line-height: 1.6; color: #CBD5E1; font-style: italic;">
                      "{safe_drill_prompt}"
                    </p>
                  </td>
                </tr>
              </table>
            </td>
          </tr>
          <tr>
            <td align="center" style="padding: 0 32px 32px;">
              <a href="{safe_cta_url}" style="display: inline-block; padding: 14px 32px; background: linear-gradient(135deg, #7C3AED 0%, #06B6D4 100%); color: #FFFFFF; font-size: 14px; font-weight: 800; text-decoration: none; border-radius: 10px; box-shadow: 0 8px 20px rgba(124, 58, 237, 0.35); letter-spacing: 0.3px;">
                Solve Today's Conceptual Drill (+50 XP) &rarr;
              </a>
              <div style="margin-top: 12px; font-size: 12px; color: #64748B;">
                Takes ~5 minutes • Protects your practice streak
              </div>
            </td>
          </tr>
          <tr>
            <td style="padding: 20px 32px; background: #0F1026; border-top: 1px solid rgba(124, 58, 237, 0.15); text-align: center;">
              <p style="margin: 0 0 6px; font-size: 12px; color: #94A3B8;">
                AI Career Preparation Agent
              </p>
              <p style="margin: 0; font-size: 11px; color: #64748B;">
                Automated Career Preparation & Daily Practice Platform
              </p>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""


class DevelopmentEmailService(BaseEmailService):
    """
    Simulated development mode email service.
    Logs structured notifications to terminal console and creates preview records
    without requiring SMTP credentials.
    """

    def send_email(
        self,
        recipient_email: str,
        candidate_name: str,
        target_role: str,
        current_streak: int,
        drill_title: str,
        drill_prompt: str,
        primary_skill: str,
        subject: Optional[str] = None,
        cta_url: str = "http://localhost:5173/daily-challenge"
    ) -> Dict[str, Any]:
        clean_first_name = candidate_name.split()[0] if candidate_name else "Candidate"
        computed_subject = subject or (
            f"🔥 Keep your streak alive, {clean_first_name}! Today's {primary_skill} drill is ready"
            if current_streak > 0
            else f"🎯 Your {primary_skill} practice drill is waiting ({target_role})"
        )

        html_content = self.build_html_template(
            candidate_name=candidate_name,
            target_role=target_role,
            current_streak=current_streak,
            drill_title=drill_title,
            drill_prompt=drill_prompt,
            primary_skill=primary_skill,
            cta_url=cta_url
        )

        body_preview = (
            f"Hello {candidate_name},\n\n"
            f"Your AI Career Coach detected daily preparation is pending for {target_role}.\n"
            f"Focus Area: {primary_skill}\n"
            f"Challenge: {drill_title}\n\n"
            f"Prompt:\n\"{drill_prompt}\"\n\n"
            f"Complete this 5-minute drill to earn +50 XP and protect your {current_streak}-day streak!"
        )

        now_iso = datetime.now(timezone.utc).isoformat()

        safe_subject = computed_subject.encode("ascii", "replace").decode("ascii")
        safe_prompt = drill_prompt.encode("ascii", "replace").decode("ascii")
        safe_title = drill_title.encode("ascii", "replace").decode("ascii")
        try:
            print("\n" + "=" * 80)
            print("[PROACTIVE DAILY PRACTICE REMINDER - DEVELOPMENT MODE]")
            print(f"Timestamp: {now_iso}")
            print(f"Recipient: {recipient_email}")
            print(f"Subject:   {safe_subject}")
            print(f"Candidate: {candidate_name} | Role: {target_role} | Streak: {current_streak} days")
            print(f"Focus:     {primary_skill} -> {safe_title}")
            print(f"Prompt:    {safe_prompt}")
            print("Status:    Recorded to SQLite Database (Development Mode - No SMTP credentials required)")
            print("=" * 80 + "\n")
        except Exception:
            pass

        return {
            "status": "development",
            "delivered": False,
            "email_sent": False,
            "mode": "development",
            "recipient": recipient_email,
            "subject": computed_subject,
            "bodyPreview": body_preview,
            "htmlContent": html_content,
            "timestamp": now_iso,
            "explanation": "Simulated in Development Mode. Full HTML rendered and logged to terminal without SMTP dispatch."
        }

    def send_generic_email(
        self,
        recipient_email: str,
        subject: str,
        html_body: str,
        plain_text: Optional[str] = None
    ) -> Dict[str, Any]:
        now_iso = datetime.now(timezone.utc).isoformat()
        try:
            print("\n" + "=" * 80)
            print("[GENERIC EMAIL NOTIFICATION - DEVELOPMENT MODE]")
            print(f"Timestamp: {now_iso}")
            print(f"Recipient: {recipient_email}")
            print(f"Subject:   {subject}")
            print("Status:    Simulated in Development Mode (No SMTP credentials configured)")
            print("=" * 80 + "\n")
        except Exception:
            pass
        return {
            "status": "development",
            "delivered": False,
            "email_sent": False,
            "mode": "development",
            "recipient": recipient_email,
            "subject": subject,
            "timestamp": now_iso
        }


class SMTPEmailService(BaseEmailService):
    """
    Production SMTP delivery service using TLS/SSL credentials from environment.
    ProtocolShield-aligned implementation supporting port 587 STARTTLS and port 465 SSL.
    """

    def __init__(self):
        cfg = _resolve_smtp_config()
        self.host = cfg["host"]
        self.port = cfg["port"]
        self.user = cfg["user"]
        self.password = cfg["password"]
        self.sender = cfg["sender"] or "noreply@career-agent.dev"
        self.sender_name = cfg["sender_name"]
        self.use_tls = cfg["use_tls"]

    def _refresh_config(self) -> None:
        cfg = _resolve_smtp_config()
        self.host = cfg["host"] or self.host
        self.port = cfg["port"]
        self.user = cfg["user"]
        self.password = cfg["password"]
        self.sender = cfg["sender"] or self.sender
        self.sender_name = cfg["sender_name"]
        self.use_tls = cfg["use_tls"]

    def _dispatch_smtp_message(self, recipient_email: str, msg: MIMEMultipart) -> None:
        self._refresh_config()
        if not self.host:
            raise EmailDeliveryError("SMTP_HOST is not configured.")
        if not self.sender:
            raise EmailDeliveryError("EMAIL_FROM / SMTP_USER is not configured.")

        if self.port == 465 and not self.use_tls:
            with smtplib.SMTP_SSL(self.host, self.port, timeout=12) as server:
                if self.user and self.password:
                    server.login(self.user, self.password)
                server.sendmail(self.sender, [recipient_email], msg.as_string())
        else:
            with smtplib.SMTP(self.host, self.port, timeout=12) as server:
                server.ehlo()
                if self.use_tls:
                    server.starttls()
                    server.ehlo()
                if self.user and self.password:
                    server.login(self.user, self.password)
                server.sendmail(self.sender, [recipient_email], msg.as_string())

    def send_email(
        self,
        recipient_email: str,
        candidate_name: str,
        target_role: str,
        current_streak: int,
        drill_title: str,
        drill_prompt: str,
        primary_skill: str,
        subject: Optional[str] = None,
        cta_url: str = "http://localhost:5173/daily-challenge"
    ) -> Dict[str, Any]:
        clean_first_name = candidate_name.split()[0] if candidate_name else "Candidate"
        computed_subject = subject or f"🔥 Keep your streak alive, {clean_first_name}! Today's {primary_skill} drill is ready"

        html_content = self.build_html_template(
            candidate_name=candidate_name,
            target_role=target_role,
            current_streak=current_streak,
            drill_title=drill_title,
            drill_prompt=drill_prompt,
            primary_skill=primary_skill,
            cta_url=cta_url
        )

        plain_text = (
            f"Hello {candidate_name},\n\n"
            f"Your daily {target_role} preparation drill is waiting:\n"
            f"Topic: {drill_title} ({primary_skill})\n\n"
            f"\"{drill_prompt}\"\n\n"
            f"Complete it here: {cta_url}\n"
        )

        now_iso = datetime.now(timezone.utc).isoformat()

        try:
            self._refresh_config()
            msg = MIMEMultipart("alternative")
            msg["Subject"] = computed_subject
            msg["From"] = f"{self.sender_name} <{self.sender}>" if self.sender_name else self.sender
            msg["To"] = recipient_email
            msg.attach(MIMEText(plain_text, "plain", "utf-8"))
            msg.attach(MIMEText(html_content, "html", "utf-8"))

            self._dispatch_smtp_message(recipient_email, msg)
            logger.info("Successfully sent live SMTP email to %s", recipient_email)
            return {
                "status": "sent",
                "delivered": True,
                "email_sent": True,
                "mode": "smtp",
                "recipient": recipient_email,
                "subject": computed_subject,
                "bodyPreview": plain_text[:200] + "...",
                "htmlContent": html_content,
                "timestamp": now_iso,
                "explanation": f"Delivered via live SMTP ({self.host}:{self.port})"
            }
        except Exception as exc:
            logger.error("SMTP email dispatch failed: %s", type(exc).__name__)
            return {
                "status": "failed",
                "delivered": False,
                "email_sent": False,
                "mode": "smtp",
                "recipient": recipient_email,
                "subject": computed_subject,
                "bodyPreview": plain_text[:200] + "...",
                "htmlContent": html_content,
                "timestamp": now_iso,
                "explanation": f"SMTP dispatch failed: {type(exc).__name__}"
            }

    def send_generic_email(
        self,
        recipient_email: str,
        subject: str,
        html_body: str,
        plain_text: Optional[str] = None
    ) -> Dict[str, Any]:
        self._refresh_config()
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = f"{self.sender_name} <{self.sender}>" if self.sender_name else self.sender
        msg["To"] = recipient_email
        if plain_text:
            msg.attach(MIMEText(plain_text, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))
        try:
            self._dispatch_smtp_message(recipient_email, msg)
            return {"status": "sent", "delivered": True, "email_sent": True, "mode": "smtp", "recipient": recipient_email}
        except Exception as exc:
            logger.error("SMTP generic email dispatch failed: %s", type(exc).__name__)
            return {"status": "failed", "delivered": False, "email_sent": False, "mode": "smtp", "error": type(exc).__name__}


def send_password_reset_email(
    recipient_email: str,
    reset_token: str,
    candidate_name: str = "Candidate",
    frontend_origin: str = "",
) -> None:
    """
    Delivers password-reset link and single-use verification token strictly via SMTP.
    Raises EmailDeliveryError on unconfigured provider or SMTP failure without exposing secrets or raw tokens.
    """
    if not is_email_configured():
        raise EmailDeliveryError("SMTP email delivery is not configured.")

    subject, plain_text, html_body = build_password_reset_bodies(
        reset_token=reset_token,
        candidate_name=candidate_name,
        frontend_origin=frontend_origin,
    )
    smtp_service = SMTPEmailService()
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"{smtp_service.sender_name} <{smtp_service.sender}>" if smtp_service.sender_name else smtp_service.sender
    msg["To"] = recipient_email
    msg.attach(MIMEText(plain_text, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    try:
        smtp_service._dispatch_smtp_message(recipient_email, msg)
        logger.info("Password reset email delivered via SMTP to %s", recipient_email)
    except EmailDeliveryError:
        raise
    except smtplib.SMTPAuthenticationError as exc:
        logger.error("Password reset SMTP authentication failed (code=%s): verify SMTP_USER and SMTP_PASSWORD (Gmail requires a valid 16-char App Password).", exc.smtp_code)
        raise EmailDeliveryError("SMTP authentication failed. Please verify SMTP_USER and SMTP_PASSWORD (App Password).") from exc
    except smtplib.SMTPServerDisconnected as exc:
        logger.error("Password reset SMTP connection closed unexpectedly (common when Gmail rejects credentials with 535 BadCredentials or TLS/network drops).")
        raise EmailDeliveryError("SMTP server closed the connection (check SMTP credentials/App Password).") from exc
    except (smtplib.SMTPException, OSError) as exc:
        logger.error("Password reset SMTP delivery failed: %s", type(exc).__name__)
        raise EmailDeliveryError("SMTP email provider is currently unavailable.") from exc


class CascadingEmailService(BaseEmailService):
    """
    High-availability email dispatcher that tries primary provider (e.g. SMTP),
    automatically falling back to secondary or safe Development logger
    if delivery encounters network or configuration issues.
    """

    def __init__(self, services):
        self.services = [s for s in services if s is not None]

    def send_email(self, *args, **kwargs) -> Dict[str, Any]:
        last_res = None
        for s in self.services:
            try:
                res = s.send_email(*args, **kwargs)
                if res and (res.get("email_sent") or res.get("delivered")):
                    return res
                last_res = res
            except Exception as exc:
                logger.warning("CascadingEmailService: %s send_email failed: %s", type(s).__name__, type(exc).__name__)
        return last_res or self.services[-1].send_email(*args, **kwargs)

    def send_generic_email(self, *args, **kwargs) -> Dict[str, Any]:
        last_res = None
        for s in self.services:
            try:
                res = s.send_generic_email(*args, **kwargs)
                if res and (res.get("email_sent") or res.get("delivered")):
                    return res
                last_res = res
            except Exception as exc:
                logger.warning("CascadingEmailService: %s send_generic_email failed: %s", type(s).__name__, type(exc).__name__)
        return last_res or self.services[-1].send_generic_email(*args, **kwargs)


def get_email_service() -> BaseEmailService:
    """
    Factory selecting SMTP email delivery with safe Development fallback:
    1. SMTP Service (when EMAIL_PROVIDER/EMAIL_MODE='smtp' or SMTP credentials are configured)
    2. Development Email Service (safe console logging & database auditing)
    """
    cfg = _resolve_smtp_config()
    mode = cfg["provider"]

    if mode == "development":
        return DevelopmentEmailService()
    if mode == "smtp":
        if is_email_configured():
            return SMTPEmailService()
        return DevelopmentEmailService()

    if is_email_configured():
        return SMTPEmailService()
    return DevelopmentEmailService()


# Global default email service instance
email_service = get_email_service()
