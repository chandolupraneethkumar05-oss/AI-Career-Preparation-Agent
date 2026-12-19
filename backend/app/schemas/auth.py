"""
Authentication & Authorization Pydantic Schemas
AI Career Preparation Agent (ProtocolShield-aligned)
"""

import re
from typing import Optional
from pydantic import BaseModel, Field, field_validator
from .profile import UserResponse

_EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _validate_email(value: str) -> str:
    cleaned = (value or "").strip().lower()
    if not _EMAIL_REGEX.match(cleaned):
        raise ValueError("Please provide a valid email address.")
    return cleaned


def _validate_password_bytes(value: str) -> str:
    if len(value.encode("utf-8")) > 72:
        raise ValueError("Password exceeds maximum supported length of 72 bytes.")
    return value


class RegisterRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=128, description="Candidate full name")
    email: str = Field(..., min_length=3, max_length=128, description="Candidate email address")
    password: str = Field(..., min_length=6, max_length=72, description="Account password (6 to 72 characters)")
    target_role: Optional[str] = Field("Machine Learning Engineer", max_length=64, description="Target career role")
    role: Optional[str] = Field(None, description="Ignored for privilege escalation; public signup creates candidate accounts")

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        return _validate_email(v)

    @field_validator("name")
    @classmethod
    def check_name(cls, v: str) -> str:
        cleaned = (v or "").strip()
        if not cleaned:
            raise ValueError("Name cannot be blank.")
        return cleaned

    @field_validator("password")
    @classmethod
    def check_password_len(cls, v: str) -> str:
        return _validate_password_bytes(v)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=128, description="Candidate email address")
    password: str = Field(..., min_length=1, max_length=72, description="Account password")
    expected_role: Optional[str] = Field(None, description="Optional portal role assertion")

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        return _validate_email(v)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse
    is_demo: bool = False


class ForgotPasswordRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=128, description="Registered candidate email address")

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        return _validate_email(v)


class ForgotPasswordResponse(BaseModel):
    success: bool
    message: str
    email: str
    reset_token: Optional[str] = Field(None, description="One-time signed reset token for local dev recovery only")
    reset_link: Optional[str] = Field(None, description="Direct password recovery URL for local dev only")
    delivered_via: str = "smtp"


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=10, max_length=256, description="Single-use password reset token")
    new_password: str = Field(..., min_length=6, max_length=72, description="New account password (6-72 characters)")

    @field_validator("token")
    @classmethod
    def check_token(cls, v: str) -> str:
        cleaned = (v or "").strip()
        if len(cleaned) < 10:
            raise ValueError("Reset token must be at least 10 characters.")
        return cleaned

    @field_validator("new_password")
    @classmethod
    def check_new_password_len(cls, v: str) -> str:
        return _validate_password_bytes(v)


class ResetPasswordResponse(BaseModel):
    success: bool
    message: str


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=72)
    new_password: str = Field(..., min_length=6, max_length=72)

    @field_validator("new_password")
    @classmethod
    def check_new_password_len(cls, v: str) -> str:
        return _validate_password_bytes(v)


class PromoteUserRequest(BaseModel):
    user_id: str = Field(..., min_length=3, max_length=64)
    target_role: str = Field(..., description="Target account role: 'candidate', 'recruiter', or 'admin'")


class GoogleSignInRequest(BaseModel):
    id_token: str = Field(..., min_length=16, max_length=4096)
    expected_role: Optional[str] = Field(None, max_length=32)


class GitHubStartRequest(BaseModel):
    redirect_uri: Optional[str] = Field(None, max_length=512)
    redirect_to: Optional[str] = Field("/dashboard", max_length=256)
    expected_role: Optional[str] = Field(None, max_length=32)


class GitHubStartResponse(BaseModel):
    authorize_url: str
    state: str
    redirect_uri: str


class GitHubCallbackRequest(BaseModel):
    code: str = Field(..., min_length=4, max_length=512)
    state: str = Field(..., min_length=10, max_length=2048)
    redirect_uri: Optional[str] = Field(None, max_length=512)


class AuthProvidersResponse(BaseModel):
    email: bool = True
    google: bool = False
    google_client_id: Optional[str] = None
    github: bool = False
    smtp: bool = False
    demo: bool = True
