from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class RegisterRequest(BaseModel):
    # extra="forbid": a sign-up that tries to send "role" (or anything else)
    # is rejected outright. Every self-registered account is a normal user.
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=1, max_length=120)
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=254)
    password: str = Field(max_length=128)


class UserOut(BaseModel):
    id: str
    email: str
    full_name: str
    role: Literal["admin", "user"]
    is_active: bool
    created_at: str | None = None
    last_login_at: str | None = None


class AuthResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    user: UserOut


class UserList(BaseModel):
    items: list[UserOut]
    total: int


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["admin", "user"] | None = None
    is_active: bool | None = None


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=1, max_length=120)


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(max_length=128)
    new_password: str = Field(max_length=128)


class CodeSent(BaseModel):
    """A code was emailed (or, for password reset, would have been)."""

    email: str
    expires_in: int
    resend_in: int
    # "console": no mail server is configured, the code is in the backend log
    delivery: Literal["email", "console"] = "email"


class EmailRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=254)


class CodeVerify(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=254)
    code: str = Field(max_length=12)


class EmailCodeResult(BaseModel):
    """After a sign-in code: signed in, or (new email) a token to finish sign-up."""

    status: Literal["signed_in", "needs_profile"]
    access_token: str | None = None
    token_type: Literal["bearer"] = "bearer"
    user: UserOut | None = None
    signup_token: str | None = None


class CompleteSignup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=254)
    signup_token: str = Field(max_length=100)
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(max_length=128)


class PasswordResetConfirm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=254)
    code: str = Field(max_length=12)
    new_password: str = Field(max_length=128)
