"""
FastAPI Request Dependencies & Security Guards
AI Career Preparation Agent
"""

from typing import Optional
from fastapi import Depends, HTTPException, Header, Request, Query, status
from sqlalchemy.orm import Session

from ..db.database import get_db
from ..db.models import User
from ..core.security import decode_access_token


def get_token_from_header(authorization: Optional[str] = Header(None)) -> Optional[str]:
    """Extracts raw bearer token from the Authorization header."""
    if not authorization:
        return None
    parts = authorization.split()
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1]
    return None


def _verify_token_version(user: User, payload: dict) -> None:
    """
    Validates that the JWT's token_version matches the user's current token_version.
    Ensures password resets, role changes, and logout-all actions immediately invalidate prior JWTs.
    """
    user_tv = getattr(user, "token_version", 1)
    if user_tv is None:
        user_tv = 1
    jwt_tv = payload.get("token_version", 1)
    if isinstance(jwt_tv, bool) or not isinstance(jwt_tv, int) or jwt_tv != user_tv:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has been revoked due to recent security credentials change. Please log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )


def get_optional_current_user(
    request: Request = None,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db)
) -> Optional[User]:
    """
    Attempts to resolve authenticated user from Bearer token.
    Validates token signature, expiration, token_version, and server-side revocation against database.
    Returns User if valid token is provided, or None if no authorization credentials were supplied.
    If an authorization header IS provided but is invalid, expired, or revoked, strictly raises HTTP 401
    to prevent sensitive endpoints from silently treating forged or expired tokens as anonymous access.
    """
    if not authorization or not authorization.strip():
        return None

    token = get_token_from_header(authorization)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authorization header format. Expected 'Bearer <token>'.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_access_token(token, db=db)
    if not payload or "sub" not in payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid, expired, or revoked authentication credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = payload["sub"]
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user account not found.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    _verify_token_version(user, payload)
    return user


def get_current_user(
    request: Request = None,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db)
) -> User:
    """
    Guarantees user is genuinely authenticated with a verified, unrevoked bearer token.
    Raises HTTP 401 if token is missing, invalid, expired, revoked, or version-mismatched.
    Query-string tokens are not accepted for standard API operations.
    """
    token = get_token_from_header(authorization)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided. Please sign in.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_access_token(token, db=db)
    if not payload or "sub" not in payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid, expired, or revoked authentication credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = payload["sub"]
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user account not found.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    _verify_token_version(user, payload)
    return user


def require_role(allowed_roles: list[str]):
    """
    Factory creating a FastAPI dependency enforcing Role-Based Access Control (RBAC).
    """
    normalized_allowed = {r.lower().strip() for r in allowed_roles}

    def role_checker(current_user: User = Depends(get_current_user)) -> User:
        acct_role = (getattr(current_user, "account_role", "candidate") or "candidate").lower().strip()
        legacy_role = (getattr(current_user, "role", "") or "").lower().strip()
        if (
            acct_role == "admin"
            or legacy_role == "admin"
            or acct_role in normalized_allowed
            or legacy_role in normalized_allowed
        ):
            return current_user

        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: Insufficient permissions. Required role: {', '.join(allowed_roles)}."
        )

    return role_checker


def verify_user_ownership(
    requested_user_id: Optional[str],
    current_user: Optional[User]
) -> str:
    """
    Enforces tenant and record ownership.
    Ensures a candidate can never access, mutate, or delete another candidate's records.
    Returns effective verified user_id.
    """
    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required to perform this action.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    placeholder_ids = {None, "", "default", "usr_candidate", "user-001", "null", "undefined"}
    if requested_user_id in placeholder_ids or requested_user_id == current_user.id:
        return current_user.id

    if requested_user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You do not have permission to access resources belonging to another candidate."
        )
    return current_user.id


def get_authenticated_user_id(
    user_id: Optional[str] = Query(None, description="Candidate User ID"),
    current_user: User = Depends(get_current_user)
) -> str:
    """
    Resolves the authenticated candidate's ID.

    A caller may omit user_id or provide their own ID.
    A caller must never be allowed to select another candidate.
    """
    return verify_user_ownership(user_id, current_user)


def verify_internal_operational_access(
    x_internal_secret: Optional[str] = Header(None, alias="X-Internal-Secret"),
    current_user: Optional[User] = Depends(get_optional_current_user)
) -> bool:
    """
    Guards internal operational, scheduler, and monitoring metrics endpoints.
    Requires a valid X-Internal-Secret (matching INTERNAL_SCHEDULER_KEY or INTERNAL_SERVICE_KEY)
    or an authenticated administrator/service account.
    """
    import hmac
    import os

    internal_key = os.getenv("INTERNAL_SCHEDULER_KEY") or os.getenv("INTERNAL_SERVICE_KEY")

    if x_internal_secret:
        if internal_key and hmac.compare_digest(x_internal_secret, internal_key):
            return True
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Invalid internal operational secret."
        )

    if current_user:
        user_role = (getattr(current_user, "role", "") or "").lower().strip()
        acct_role = (getattr(current_user, "account_role", "") or "").lower().strip()
        if user_role in ("admin", "service", "system") or acct_role in ("admin", "service", "system"):
            return True
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Administrative privileges or internal service secret required."
        )

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required for internal operational access.",
        headers={"WWW-Authenticate": "Bearer"}
    )
