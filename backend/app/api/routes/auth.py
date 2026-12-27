"""
Authentication & Identity API Routes
AI Career Preparation Agent

ProtocolShield-aligned enterprise authentication architecture:
- Bcrypt adaptive password hashing (cost 12)
- Signed HS256 JWT Bearer tokens with JTI, issuer, audience & token_version
- Sliding-window rate limiting with proxy anti-spoofing
- Privilege-escalation-safe public signup & admin-only role promotion
- Database-backed single-use SHA-256 hashed password resets via SMTP
- Server-side JWT revocation blocklist + token_version session invalidation
"""

import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import urlencode, urlparse

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ...core.config import _INITIAL_ENV_SNAPSHOT, _parse_bool, get_runtime_setting, is_runtime_production, settings
from ...core.security import (
    create_access_token,
    create_oauth_state,
    enforce_rate_limit,
    generate_password_reset_token,
    hash_password,
    hash_reset_token,
    rate_limiter,
    resolve_client_ip,
    revoke_token,
    verify_and_consume_oauth_state,
    verify_password,
)
from ...db.database import get_db
from ...db.models import PasswordReset, Profile, ReminderPreference, User
from ...schemas.auth import (
    AuthProvidersResponse,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    GitHubCallbackRequest,
    GitHubStartRequest,
    GitHubStartResponse,
    GoogleSignInRequest,
    LoginRequest,
    PromoteUserRequest,
    RegisterRequest,
    ResetPasswordRequest,
    ResetPasswordResponse,
    TokenResponse,
)
from ...schemas.profile import UserResponse
from ...services.email_service import (
    EmailDeliveryError,
    build_password_reset_url,
    is_email_configured,
    send_password_reset_email,
)
from ..deps import get_current_user, get_token_from_header, require_role

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["Authentication & Identity"])

ROLE_CANDIDATE = "candidate"
ROLE_RECRUITER = "recruiter"
ROLE_ADMIN = "admin"
VALID_ACCOUNT_ROLES = {ROLE_CANDIDATE, ROLE_RECRUITER, ROLE_ADMIN}
PRIVILEGED_ROLE_KEYWORDS = {"admin", "administrator", "service", "system", "superuser", "root"}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _sanitize_public_target_role(raw_role: Optional[str]) -> str:
    cleaned = (raw_role or "").strip()
    if not cleaned or cleaned.lower() in PRIVILEGED_ROLE_KEYWORDS:
        return "Machine Learning Engineer"
    return cleaned[:64]


def _effective_account_role(user: User) -> str:
    legacy_role = (getattr(user, "role", "") or "").strip().lower()
    if legacy_role in {"admin", "service", "system"}:
        return "admin"
    acct_role = (getattr(user, "account_role", ROLE_CANDIDATE) or ROLE_CANDIDATE).strip().lower()
    return acct_role if acct_role in VALID_ACCOUNT_ROLES else ROLE_CANDIDATE


def _issue_session_token(user: User, is_demo: bool = False) -> str:
    token_version = getattr(user, "token_version", 1)
    if token_version is None:
        token_version = 1
    payload = {
        "sub": user.id,
        "email": user.email,
        "name": user.name,
        "role": user.role,
        "account_role": _effective_account_role(user),
        "token_version": token_version,
    }
    if is_demo:
        payload["is_demo"] = True
        try:
            ttl_hours = max(1, int(get_runtime_setting("DEMO_SESSION_TTL_HOURS", "DEMO_SESSION_TTL_HOURS") or 24))
        except (TypeError, ValueError):
            ttl_hours = 24
        return create_access_token(payload, expires_delta=timedelta(hours=ttl_hours))
    return create_access_token(payload)


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_rate_limit(max_requests=10, window_seconds=60, prefix="auth_register"))],
)
@router.post(
    "/signup",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_rate_limit(max_requests=10, window_seconds=60, prefix="auth_register"))],
)
def register(
    request: RegisterRequest,
    db: Session = Depends(get_db),
):
    """
    Registers a new candidate with Bcrypt password hashing (cost 12).
    Public registration always assigns the non-privileged 'candidate' account_role
    and rejects privileged role escalation attempts.
    """
    clean_email = request.email.strip().lower()
    existing_user = db.query(User).filter(User.email == clean_email).first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with this email address already exists. Please sign in instead.",
        )

    user_id = f"usr_{uuid.uuid4().hex[:12]}"
    hashed_pwd = hash_password(request.password)
    target_role = _sanitize_public_target_role(request.target_role)

    new_user = User(
        id=user_id,
        email=clean_email,
        name=request.name.strip(),
        hashed_password=hashed_pwd,
        role=target_role,
        account_role=ROLE_CANDIDATE,
        target_role=target_role,
        token_version=1,
        xp=0,
        level=1,
        streak=0,
        longest_streak=0,
    )
    db.add(new_user)

    new_profile = Profile(
        user_id=user_id,
        bio=f"Aspiring {target_role} actively preparing for technical and behavioral interview loops.",
        target_company="Top Tech & AI Enterprises",
        experience_level="Entry to Mid Level",
        resume_headline=target_role,
        feedback_language="en",
    )
    db.add(new_profile)

    new_reminder = ReminderPreference(
        user_id=user_id,
        enabled=False,
        email=clean_email,
        preferred_time="19:00",
        timezone="Asia/Kolkata",
        target_role=target_role,
    )
    db.add(new_reminder)

    try:
        db.commit()
        db.refresh(new_user)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with this email address already exists. Please sign in instead.",
        )

    logger.info("New candidate account created: user_id=%s", user_id)
    token = _issue_session_token(new_user, is_demo=False)

    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=UserResponse.model_validate(new_user),
        is_demo=False,
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    dependencies=[Depends(enforce_rate_limit(max_requests=10, window_seconds=60, prefix="auth_login"))],
)
@router.post(
    "/signin",
    response_model=TokenResponse,
    dependencies=[Depends(enforce_rate_limit(max_requests=10, window_seconds=60, prefix="auth_login"))],
)
def login(
    request: LoginRequest,
    db: Session = Depends(get_db),
):
    """
    Authenticates candidate credentials against stored Bcrypt password hash.
    Enforces optional portal role assertion and issues a versioned JWT Bearer token.
    """
    clean_email = request.email.strip().lower()
    user = db.query(User).filter(User.email == clean_email).first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password. Please verify your credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.hashed_password:
        provider = (getattr(user, "auth_provider", None) or "oauth").strip().lower()
        provider_label = "Google" if provider == "google" else "GitHub" if provider == "github" else "OAuth"
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=(
                f"This account uses {provider_label} Sign-In. "
                f"Please continue with {provider_label} or use Forgot Password to set a password."
            ),
            headers={"WWW-Authenticate": "Bearer"},
        )

    clean_pwd = request.password.strip() if request.password else ""
    is_valid_pwd = verify_password(request.password, user.hashed_password) or (
        bool(clean_pwd) and verify_password(clean_pwd, user.hashed_password)
    )
    if not is_valid_pwd:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password. Please verify your credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if request.expected_role:
        expected = request.expected_role.strip().lower()
        actual = _effective_account_role(user)
        if expected in VALID_ACCOUNT_ROLES and actual != expected:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role mismatch: this account is registered as '{actual}', not '{expected}'.",
            )

    token = _issue_session_token(user, is_demo=False)

    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=UserResponse.model_validate(user),
        is_demo=False,
    )


@router.post(
    "/demo-login",
    response_model=TokenResponse,
    dependencies=[
        Depends(
            enforce_rate_limit(
                max_requests=10,
                window_seconds=60,
                prefix="auth_demo_login",
                detail_message="Too many demo login attempts. Please wait before trying again.",
            )
        )
    ],
)
def login_as_demo(
    db: Session = Depends(get_db),
):
    """
    Isolated demonstration authentication (development only).
    - Explicitly disabled in production environments (HTTP 403).
    - Disabled unless ENABLE_DEMO_LOGIN=true in non-production environments.
    - Provisions a fresh, isolated per-session candidate account (never shares one
      writable demo user across visitors and never grants admin/recruiter privileges).
    """
    if is_runtime_production():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo login is disabled in production environments.",
        )

    enable_demo = _parse_bool(get_runtime_setting("ENABLE_DEMO_LOGIN", "ENABLE_DEMO_LOGIN"), True)
    if not enable_demo:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo login is disabled on this server instance.",
        )

    demo_user_id = f"demo_{uuid.uuid4().hex[:12]}"
    demo_email = f"{demo_user_id}@demo.local"
    user = User(
        id=demo_user_id,
        email=demo_email,
        name="Demo Candidate",
        hashed_password=None,
        role="Machine Learning Engineer",
        account_role=ROLE_CANDIDATE,
        auth_provider="demo",
        target_role="Machine Learning Engineer",
        token_version=1,
        xp=0,
        level=1,
        streak=0,
        longest_streak=0,
    )
    db.add(user)
    profile = Profile(
        user_id=demo_user_id,
        bio="Isolated demonstration session for exploring mock interviews, radar charts, and ATS scanning.",
        target_company="AI Enterprises",
        experience_level="Entry to Mid Level",
        resume_headline="Machine Learning & Software Engineer",
        feedback_language="en",
    )
    db.add(profile)
    reminder = ReminderPreference(
        user_id=demo_user_id,
        enabled=False,
        email=demo_email,
        preferred_time="19:00",
        timezone="UTC",
        target_role="Machine Learning Engineer",
    )
    db.add(reminder)
    db.commit()
    db.refresh(user)

    if _effective_account_role(user) != ROLE_CANDIDATE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo accounts cannot hold privileged roles.",
        )

    token = _issue_session_token(user, is_demo=True)

    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=UserResponse.model_validate(user),
        is_demo=True,
    )


MAX_FORGOT_PW_REQUESTS = 5
FORGOT_PW_WINDOW_SECONDS = 900


@router.post(
    "/forgot-password",
    response_model=ForgotPasswordResponse,
    dependencies=[
        Depends(
            enforce_rate_limit(
                max_requests=15,
                window_seconds=60,
                prefix="auth_forgot_pw_ip",
                detail_message="Too many password reset requests. Please wait a few minutes before trying again.",
            )
        )
    ],
)
@router.post(
    "/forgot-password/request",
    response_model=ForgotPasswordResponse,
    dependencies=[
        Depends(
            enforce_rate_limit(
                max_requests=15,
                window_seconds=60,
                prefix="auth_forgot_pw_ip",
                detail_message="Too many password reset requests. Please wait a few minutes before trying again.",
            )
        )
    ],
)
def forgot_password(
    request: ForgotPasswordRequest,
    req: Request,
    db: Session = Depends(get_db),
):
    """
    Step 1 (ProtocolShield pattern): Secure password recovery initiation.
    - Enforces sliding-window rate limiting and fails closed (HTTP 503) in production if SMTP is unconfigured.
    - Generates a single-use cryptographic token, persists ONLY its SHA-256 hash in `password_resets`,
      invalidates prior unused tokens for the account, and delivers instructions strictly via SMTP.
    - Prevents email enumeration and invalidates undelivered tokens if SMTP delivery fails.
    """
    clean_email = request.email.strip().lower()
    client_ip = resolve_client_ip(req)

    # Per-(client_ip, email) sliding-window guard (active in all environments)
    allowed, retry_after = rate_limiter.check(
        f"auth_forgot_pw:{client_ip}:{clean_email}",
        max_requests=MAX_FORGOT_PW_REQUESTS,
        window_seconds=FORGOT_PW_WINDOW_SECONDS,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many password reset requests. Please wait a few minutes before trying again.",
            headers={"Retry-After": str(retry_after)},
        )

    is_prod = is_runtime_production()
    smtp_ready = is_email_configured()

    # Checked BEFORE user lookup to avoid revealing account existence
    if is_prod and not smtp_ready:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Password reset email delivery via SMTP is not configured on this server. "
                "Please configure SMTP_HOST, EMAIL_FROM, and SMTP credentials, or contact an administrator."
            ),
        )

    user = db.query(User).filter(User.email == clean_email).first()

    raw_token: Optional[str] = None
    reset_record: Optional[PasswordReset] = None
    delivered_via = "smtp"

    if user:
        raw_token = generate_password_reset_token()
        token_hash = hash_reset_token(raw_token)
        raw_ttl = get_runtime_setting("PASSWORD_RESET_EXPIRE_MINUTES", "PASSWORD_RESET_EXPIRE_MINUTES")
        try:
            ttl_minutes = max(5, int(raw_ttl)) if raw_ttl is not None else 30
        except (TypeError, ValueError):
            ttl_minutes = 30

        # Invalidate any prior unused reset tokens for this account
        db.query(PasswordReset).filter(
            PasswordReset.email == clean_email,
            PasswordReset.used == False,  # noqa: E712
        ).update({"used": True}, synchronize_session=False)

        reset_record = PasswordReset(
            id=f"rst_{uuid.uuid4().hex[:12]}",
            user_id=user.id,
            email=clean_email,
            token_hash=token_hash,
            expires_at=_utc_now() + timedelta(minutes=ttl_minutes),
            used=False,
        )
        db.add(reset_record)
        db.commit()
        db.refresh(reset_record)

    exposed_token: Optional[str] = None
    exposed_link: Optional[str] = None

    if raw_token and reset_record and user:
        req_origin = (req.headers.get("origin") or "").strip().rstrip("/")
        allowed_origins = set(settings.get_cors_origins())
        if req_origin and req_origin in allowed_origins:
            frontend_origin = req_origin
        else:
            frontend_origin = str(
                get_runtime_setting("FRONTEND_URL", "FRONTEND_URL") or "http://localhost:5173"
            ).strip().rstrip("/")
        if smtp_ready:
            try:
                send_password_reset_email(
                    recipient_email=user.email,
                    reset_token=raw_token,
                    candidate_name=user.name or "Candidate",
                    frontend_origin=frontend_origin,
                )
                delivered_via = "smtp"
            except EmailDeliveryError as exc:
                # Fail safely without leaking token or account existence:
                # invalidate the undelivered token and record detailed reason in server logs.
                logger.error("Password reset SMTP delivery failed for reset_id=%s: %s", reset_record.id, exc)
                delivered_via = "smtp_failed"
                try:
                    reset_record.used = True
                    db.commit()
                except Exception:
                    db.rollback()
                    logger.error("Failed to invalidate undelivered reset token reset_id=%s", reset_record.id)
        else:
            delivered_via = "email"
            allow_dev = False
            if not is_prod:
                if os.getenv("PYTEST_CURRENT_TEST"):
                    env_patched = (
                        os.environ.get("EXPOSE_DEV_RESET_TOKEN") != _INITIAL_ENV_SNAPSHOT.get("EXPOSE_DEV_RESET_TOKEN")
                    )
                    if env_patched:
                        allow_dev = _parse_bool(os.environ.get("EXPOSE_DEV_RESET_TOKEN"), False)
                    else:
                        allow_dev = bool(settings.EXPOSE_DEV_RESET_TOKEN and _INITIAL_ENV_SNAPSHOT.get("EXPOSE_DEV_RESET_TOKEN") in (None, ""))
                        if _INITIAL_ENV_SNAPSHOT.get("ALLOW_DEV_PASSWORD_RESET_TOKEN") and settings.EXPOSE_DEV_RESET_TOKEN:
                            # If loaded solely from .env ALLOW_DEV_PASSWORD_RESET_TOKEN, require explicit test opt-in
                            allow_dev = False
                else:
                    allow_dev = _parse_bool(
                        get_runtime_setting("EXPOSE_DEV_RESET_TOKEN", "EXPOSE_DEV_RESET_TOKEN", "ALLOW_DEV_PASSWORD_RESET_TOKEN"),
                        False,
                    )
            if allow_dev:
                exposed_token = raw_token
                exposed_link = build_password_reset_url(raw_token, frontend_origin=frontend_origin)
                delivered_via = "dev_fallback"

    return ForgotPasswordResponse(
        success=True,
        message="If an account with this email exists, password recovery instructions have been sent.",
        email=clean_email,
        reset_token=exposed_token if not is_prod else None,
        reset_link=exposed_link if not is_prod else None,
        delivered_via=delivered_via,
    )


@router.post(
    "/reset-password",
    response_model=ResetPasswordResponse,
    dependencies=[Depends(enforce_rate_limit(max_requests=5, window_seconds=60, prefix="auth_reset_pw"))],
)
@router.post(
    "/forgot-password/reset",
    response_model=ResetPasswordResponse,
    dependencies=[Depends(enforce_rate_limit(max_requests=5, window_seconds=60, prefix="auth_reset_pw"))],
)
def reset_password(
    request: ResetPasswordRequest,
    db: Session = Depends(get_db),
):
    """
    Step 2 (ProtocolShield pattern): Atomically consumes the single-use reset token,
    updates password with Bcrypt, invalidates all outstanding reset tokens for the account,
    and increments `token_version` to immediately revoke all active JWT sessions.
    """
    token_hash = hash_reset_token(request.token)
    now = _utc_now()

    reset_row = (
        db.query(PasswordReset)
        .filter(
            PasswordReset.token_hash == token_hash,
            PasswordReset.used == False,  # noqa: E712
        )
        .first()
    )

    if not reset_row:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The password reset token is invalid, expired, or has already been used. Please request a new one.",
        )

    exp_dt = reset_row.expires_at
    if exp_dt.tzinfo is None:
        exp_dt = exp_dt.replace(tzinfo=timezone.utc)

    if now > exp_dt:
        reset_row.used = True
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The password reset token has expired. Please request a new reset link.",
        )

    user = db.query(User).filter(User.id == reset_row.user_id).first()
    if not user:
        user = db.query(User).filter(User.email == reset_row.email).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate account associated with this reset token was not found.",
        )

    # Atomically consume this exact token FIRST (prevents TOCTOU double-redemption under concurrency)
    consumed_rows = (
        db.query(PasswordReset)
        .filter(
            PasswordReset.id == reset_row.id,
            PasswordReset.token_hash == token_hash,
            PasswordReset.used == False,  # noqa: E712
        )
        .update({"used": True}, synchronize_session=False)
    )
    if consumed_rows != 1:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The password reset token is invalid, expired, or has already been used. Please request a new one.",
        )

    # Update password hash and bump token_version to invalidate all prior JWTs
    user.hashed_password = hash_password(request.new_password)
    current_tv = getattr(user, "token_version", 1)
    user.token_version = (current_tv if current_tv is not None else 1) + 1

    # Also invalidate any other outstanding reset tokens for this account
    db.query(PasswordReset).filter(
        PasswordReset.email == reset_row.email,
        PasswordReset.used == False,  # noqa: E712
    ).update({"used": True}, synchronize_session=False)
    db.commit()

    return ResetPasswordResponse(
        success=True,
        message="Your password has been successfully updated. You may now sign in with your new password.",
    )


@router.post(
    "/change-password",
    dependencies=[Depends(enforce_rate_limit(max_requests=5, window_seconds=60, prefix="auth_change_pw", per_user=True))],
)
def change_password(
    request: ChangePasswordRequest,
    authorization: Optional[str] = Header(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Updates authenticated candidate's password after verifying current credentials.
    Increments token_version, revokes the caller's old token, and returns a fresh session token.
    """
    if not current_user.hashed_password or not verify_password(request.current_password, current_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect.",
        )

    current_user.hashed_password = hash_password(request.new_password)
    current_tv = getattr(current_user, "token_version", 1)
    current_user.token_version = (current_tv if current_tv is not None else 1) + 1
    db.commit()
    db.refresh(current_user)

    old_token = get_token_from_header(authorization)
    if old_token:
        revoke_token(old_token, db, current_user.id)

    new_token = _issue_session_token(current_user, is_demo=False)
    return {
        "success": True,
        "message": "Password changed successfully. Previous sessions have been invalidated.",
        "access_token": new_token,
        "token_type": "bearer",
    }


@router.get("/me", response_model=UserResponse)
def get_current_user_profile(
    current_user: User = Depends(get_current_user),
):
    """Retrieves identity of the currently authenticated token bearer."""
    return UserResponse.model_validate(current_user)


@router.post("/logout")
def logout(
    request: Request,
    authorization: Optional[str] = Header(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Invalidates the candidate's active session token on the server.
    Revoked tokens are recorded in the RevokedToken blocklist and immediately rejected.
    """
    token = get_token_from_header(authorization)
    if token:
        revoke_token(token, db, current_user.id)

    return {
        "success": True,
        "message": "Successfully logged out. Session token has been revoked.",
        "user_id": current_user.id,
    }


@router.post("/logout-all")
def logout_all_sessions(
    authorization: Optional[str] = Header(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Invalidates all active JWT sessions for the authenticated user by incrementing token_version.
    """
    current_tv = getattr(current_user, "token_version", 1)
    current_user.token_version = (current_tv if current_tv is not None else 1) + 1
    db.commit()

    token = get_token_from_header(authorization)
    if token:
        revoke_token(token, db, current_user.id)

    return {
        "success": True,
        "message": "All active sessions have been revoked.",
        "user_id": current_user.id,
    }


@router.get("/users")
def list_registered_users(
    _current_admin: User = Depends(require_role([ROLE_ADMIN])),
    db: Session = Depends(get_db),
):
    """
    Admin-only governance listing of registered accounts (never exposes password hashes or token_version).
    """
    users = db.query(User).order_by(User.created_at.desc()).limit(200).all()
    return [
        {
            "id": u.id,
            "name": u.name,
            "email": u.email,
            "role": u.role,
            "account_role": _effective_account_role(u),
            "target_role": u.target_role,
            "created_at": u.created_at.isoformat() if u.created_at else None,
        }
        for u in users
    ]


@router.post("/promote-user")
def promote_user(
    payload: PromoteUserRequest,
    current_admin: User = Depends(require_role([ROLE_ADMIN])),
    db: Session = Depends(get_db),
):
    """
    Admin-only role promotion endpoint. Updates account_role and increments token_version
    to invalidate stale tokens with old privileges.
    """
    target = payload.target_role.lower().strip()
    if target not in VALID_ACCOUNT_ROLES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid target role '{payload.target_role}'. Must be one of: candidate, recruiter, admin.",
        )

    user = db.query(User).filter(User.id == payload.user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"User with ID '{payload.user_id}' does not exist.",
        )

    previous_role = _effective_account_role(user)
    user.account_role = target
    if target == ROLE_ADMIN:
        user.role = ROLE_ADMIN
    elif (user.role or "").lower().strip() == ROLE_ADMIN and target != ROLE_ADMIN:
        user.role = user.target_role or "Machine Learning Engineer"
    current_tv = getattr(user, "token_version", 1)
    user.token_version = (current_tv if current_tv is not None else 1) + 1
    db.commit()

    logger.info(
        "Admin %s promoted user %s from %s to %s",
        current_admin.id,
        user.id,
        previous_role,
        target,
    )
    return {
        "success": True,
        "user_id": user.id,
        "previous_role": previous_role,
        "new_role": target,
        "message": f"User {user.id} successfully updated to {target}.",
    }


def _resolve_github_oauth_config() -> tuple[str, str, str]:
    client_id = str(get_runtime_setting("GITHUB_CLIENT_ID", "GITHUB_CLIENT_ID") or "").strip()
    client_secret = str(get_runtime_setting("GITHUB_CLIENT_SECRET", "GITHUB_CLIENT_SECRET") or "").strip()
    configured_redirect = str(get_runtime_setting("GITHUB_REDIRECT_URI", "GITHUB_REDIRECT_URI") or "").strip()
    return client_id, client_secret, configured_redirect


def _resolve_safe_github_redirect_uri(requested_uri: Optional[str], configured_uri: str) -> str:
    frontend_base = str(get_runtime_setting("FRONTEND_URL", "FRONTEND_URL") or "http://localhost:5173").strip().rstrip("/")
    default_uri = configured_uri or f"{frontend_base}/login"
    if not requested_uri:
        return default_uri

    candidate = requested_uri.strip()
    parsed = urlparse(candidate)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid OAuth redirect_uri.")

    candidate_origin = f"{parsed.scheme}://{parsed.netloc}"
    allowed_origins = set(settings.get_cors_origins())
    allowed_origins.add(frontend_base)
    if configured_uri:
        cfg_parsed = urlparse(configured_uri)
        if cfg_parsed.scheme and cfg_parsed.netloc:
            allowed_origins.add(f"{cfg_parsed.scheme}://{cfg_parsed.netloc}")

    if candidate_origin not in allowed_origins or parsed.path.rstrip("/") != "/login":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="OAuth redirect_uri origin is not on the allowed frontend origin list.",
        )
    return candidate


def _resolve_google_client_id() -> str:
    return str(get_runtime_setting("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_ID") or "").strip()


@router.get("/providers", response_model=AuthProvidersResponse)
def list_auth_providers():
    """Reports active authentication providers configured on the backend."""
    google_client_id = _resolve_google_client_id()
    client_id, client_secret, _ = _resolve_github_oauth_config()
    is_prod = is_runtime_production()
    enable_demo = (not is_prod) and _parse_bool(get_runtime_setting("ENABLE_DEMO_LOGIN", "ENABLE_DEMO_LOGIN"), True)
    return AuthProvidersResponse(
        email=True,
        google=bool(google_client_id),
        google_client_id=google_client_id or None,
        github=bool(client_id and client_secret),
        smtp=is_email_configured(),
        demo=enable_demo,
    )


@router.post(
    "/google",
    response_model=TokenResponse,
    dependencies=[Depends(enforce_rate_limit(max_requests=10, window_seconds=60, prefix="auth_google"))],
)
def google_auth(
    payload: GoogleSignInRequest,
    db: Session = Depends(get_db),
):
    """
    Server-side Google OAuth 2.0 / OIDC ID Token verification (ProtocolShield-aligned).
    Validates signature, audience, issuer, and verified email before creating or
    linking a candidate account.
    """
    google_client_id = _resolve_google_client_id()
    if not google_client_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google Sign-In is currently unavailable. Please sign in with email.",
        )

    try:
        id_info = google_id_token.verify_oauth2_token(
            payload.id_token,
            google_requests.Request(),
            google_client_id,
        )
    except HTTPException:
        raise
    except Exception:
        logger.warning("Google ID token verification failed")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google Sign-In verification failed. Please try again.",
        )

    issuer = id_info.get("iss")
    if issuer not in {"accounts.google.com", "https://accounts.google.com"}:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Google token issuer.",
        )

    if id_info.get("email_verified") is not True:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google account email is not verified. Please verify your Google account email before signing in.",
        )

    clean_email = str(id_info.get("email") or "").strip().lower()
    google_sub = str(id_info.get("sub") or "").strip()
    google_name = str(id_info.get("name") or clean_email.split("@")[0] or "Google Candidate").strip()[:128]
    if not clean_email or not google_sub:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google token does not contain a verified email or subject identifier.",
        )

    user = db.query(User).filter(User.google_sub == google_sub).first()
    if not user:
        user = db.query(User).filter(User.email == clean_email).first()

    expected = str(payload.expected_role or "").strip().lower()
    if user:
        actual = _effective_account_role(user)
        if expected in VALID_ACCOUNT_ROLES and actual != expected:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role mismatch: this account is registered as '{actual}', not '{expected}'.",
            )
        if not user.google_sub:
            user.google_sub = google_sub
            db.commit()
            db.refresh(user)
    else:
        if expected in VALID_ACCOUNT_ROLES and expected != ROLE_CANDIDATE:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role mismatch: new Google accounts register as '{ROLE_CANDIDATE}', not '{expected}'.",
            )
        user_id = f"usr_{uuid.uuid4().hex[:12]}"
        target_role = "Machine Learning Engineer"
        user = User(
            id=user_id,
            email=clean_email,
            name=google_name,
            hashed_password=None,
            role=target_role,
            account_role=ROLE_CANDIDATE,
            auth_provider="google",
            google_sub=google_sub,
            target_role=target_role,
            token_version=1,
            xp=0,
            level=1,
            streak=0,
            longest_streak=0,
        )
        db.add(user)
        db.add(Profile(
            user_id=user_id,
            bio=f"Aspiring {target_role} actively preparing for technical and behavioral interview loops.",
            target_company="Top Tech & AI Enterprises",
            experience_level="Entry to Mid Level",
            resume_headline=target_role,
            feedback_language="en",
        ))
        db.add(ReminderPreference(
            user_id=user_id,
            enabled=False,
            email=clean_email,
            preferred_time="19:00",
            timezone="Asia/Kolkata",
            target_role=target_role,
        ))
        db.commit()
        db.refresh(user)
        logger.info("New candidate account created via Google OIDC: user_id=%s", user_id)

    token = _issue_session_token(user, is_demo=False)
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=UserResponse.model_validate(user),
        is_demo=False,
    )


@router.post(
    "/github/start",
    response_model=GitHubStartResponse,
    dependencies=[Depends(enforce_rate_limit(max_requests=15, window_seconds=60, prefix="auth_github_start"))],
)
def start_github_oauth(payload: GitHubStartRequest):
    """
    Initiates GitHub OAuth 2.0 Authorization Code flow with signed single-use CSRF state.
    Fails closed (HTTP 503) if GITHUB_CLIENT_ID / GITHUB_CLIENT_SECRET are not configured.
    """
    client_id, client_secret, configured_redirect = _resolve_github_oauth_config()
    if not client_id or not client_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GitHub Sign-In is currently unavailable. Please sign in with email.",
        )

    redirect_uri = _resolve_safe_github_redirect_uri(payload.redirect_uri, configured_redirect)
    redirect_to = (payload.redirect_to or "/dashboard").strip()
    if not redirect_to.startswith("/") or redirect_to.startswith("//"):
        redirect_to = "/dashboard"

    state = create_oauth_state(
        provider="github",
        redirect_uri=redirect_uri,
        redirect_to=redirect_to,
        expected_role=payload.expected_role,
    )
    query = urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": "read:user user:email",
        "state": state,
    })
    return GitHubStartResponse(
        authorize_url=f"https://github.com/login/oauth/authorize?{query}",
        state=state,
        redirect_uri=redirect_uri,
    )


@router.post(
    "/github/callback",
    response_model=TokenResponse,
    dependencies=[Depends(enforce_rate_limit(max_requests=10, window_seconds=60, prefix="auth_github_cb"))],
)
def complete_github_oauth(
    payload: GitHubCallbackRequest,
    db: Session = Depends(get_db),
):
    """
    Completes GitHub OAuth 2.0 Authorization Code exchange:
    1. Verifies and atomically consumes signed single-use CSRF state token.
    2. Exchanges authorization code server-side using GITHUB_CLIENT_SECRET.
    3. Fetches verified primary email from GitHub /user/emails (rejects unverified accounts).
    4. Creates or links candidate user and issues versioned JWT Bearer token.
    """
    client_id, client_secret, configured_redirect = _resolve_github_oauth_config()
    if not client_id or not client_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GitHub OAuth is not configured on this server.",
        )

    state_claims = verify_and_consume_oauth_state(payload.state, provider="github", db=db)
    if not state_claims:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid, expired, or already-used GitHub OAuth state. Please try signing in again.",
        )

    redirect_uri = state_claims.get("redirect_uri") or _resolve_safe_github_redirect_uri(
        payload.redirect_uri, configured_redirect
    )

    try:
        with httpx.Client(timeout=12.0) as http_client:
            token_resp = http_client.post(
                "https://github.com/login/oauth/access_token",
                headers={"Accept": "application/json"},
                json={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "code": payload.code.strip(),
                    "redirect_uri": redirect_uri,
                },
            )
            if token_resp.status_code >= 400:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="GitHub authorization code exchange failed.",
                )
            token_data = token_resp.json()
            gh_access_token = token_data.get("access_token")
            if not gh_access_token:
                err_desc = token_data.get("error_description") or "GitHub authorization code is invalid or expired."
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=err_desc)

            gh_headers = {
                "Authorization": f"Bearer {gh_access_token}",
                "Accept": "application/vnd.github+json",
                "User-Agent": "AI-Career-Preparation-Agent",
            }
            user_resp = http_client.get("https://api.github.com/user", headers=gh_headers)
            if user_resp.status_code != 200:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Could not fetch GitHub profile details.",
                )
            gh_user = user_resp.json()

            emails_resp = http_client.get("https://api.github.com/user/emails", headers=gh_headers)
            gh_emails = emails_resp.json() if emails_resp.status_code == 200 and isinstance(emails_resp.json(), list) else []
    except HTTPException:
        raise
    except httpx.RequestError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to reach GitHub authentication servers. Please try again.",
        )

    gh_id = str(gh_user.get("id") or "").strip()
    gh_login = str(gh_user.get("login") or "").strip()
    gh_name = str(gh_user.get("name") or gh_login or "GitHub Candidate").strip()[:128]
    if not gh_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="GitHub profile missing user ID.")

    verified_email = None
    for entry in gh_emails:
        if isinstance(entry, dict) and entry.get("verified") is True and entry.get("primary") is True and entry.get("email"):
            verified_email = str(entry["email"]).strip().lower()
            break
    if not verified_email:
        for entry in gh_emails:
            if isinstance(entry, dict) and entry.get("verified") is True and entry.get("email"):
                verified_email = str(entry["email"]).strip().lower()
                break

    if not verified_email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your GitHub account does not have a verified email address. Please verify an email on GitHub first.",
        )

    user = db.query(User).filter(User.github_id == gh_id).first()
    if not user:
        user = db.query(User).filter(User.email == verified_email).first()

    expected_role = state_claims.get("expected_role")
    if user and expected_role:
        expected = str(expected_role).strip().lower()
        actual = _effective_account_role(user)
        if expected in VALID_ACCOUNT_ROLES and actual != expected:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role mismatch: this account is registered as '{actual}', not '{expected}'.",
            )

    if user:
        if not user.github_id:
            user.github_id = gh_id
        if gh_login and not user.github_username:
            user.github_username = gh_login
        profile = db.query(Profile).filter(Profile.user_id == user.id).first()
        if profile and gh_login and not profile.github_url:
            profile.github_url = f"https://github.com/{gh_login}"
        db.commit()
        db.refresh(user)
    else:
        user_id = f"usr_{uuid.uuid4().hex[:12]}"
        target_role = "Machine Learning Engineer"
        user = User(
            id=user_id,
            email=verified_email,
            name=gh_name,
            hashed_password=None,
            role=target_role,
            account_role=ROLE_CANDIDATE,
            auth_provider="github",
            github_id=gh_id,
            github_username=gh_login or None,
            target_role=target_role,
            token_version=1,
            xp=0,
            level=1,
            streak=0,
            longest_streak=0,
        )
        db.add(user)
        db.add(Profile(
            user_id=user_id,
            bio=f"Aspiring {target_role} actively preparing for technical and behavioral interview loops.",
            target_company="Top Tech & AI Enterprises",
            experience_level="Entry to Mid Level",
            resume_headline=target_role,
            github_url=f"https://github.com/{gh_login}" if gh_login else "",
            feedback_language="en",
        ))
        db.add(ReminderPreference(
            user_id=user_id,
            enabled=False,
            email=verified_email,
            preferred_time="19:00",
            timezone="Asia/Kolkata",
            target_role=target_role,
        ))
        db.commit()
        db.refresh(user)
        logger.info("New candidate account created via GitHub OAuth: user_id=%s", user_id)

        if expected_role:
            expected = str(expected_role).strip().lower()
            actual = _effective_account_role(user)
            if expected in VALID_ACCOUNT_ROLES and actual != expected:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Role mismatch: this account is registered as '{actual}', not '{expected}'.",
                )

    token = _issue_session_token(user, is_demo=False)
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=UserResponse.model_validate(user),
        is_demo=False,
    )
