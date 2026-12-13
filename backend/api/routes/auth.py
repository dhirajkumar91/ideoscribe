"""Sign-up, sign-in and sign-out, with one-time codes sent by email for
sign-up, "Continue with email" and forgotten passwords.

Self-registration always creates a normal "user" account. Admin accounts
come only from an existing admin (PATCH /api/users/{id}) or from
scripts/create_admin.py on the server.
"""

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from api.schemas.auth import (
    AuthResponse,
    CodeSent,
    CodeVerify,
    CompleteSignup,
    EmailCodeResult,
    EmailRequest,
    PasswordResetConfirm,
    LoginRequest,
    PasswordChange,
    ProfileUpdate,
    RegisterRequest,
    UserOut,
)
from auth.dependencies import get_bearer_token, get_current_user
from auth.email_codes import (
    CODE_TTL,
    RESEND_COOLDOWN,
    CodeError,
    CooldownError,
    issue_code,
    issue_token,
)
from auth.email_codes import verify as verify_code
from auth.email_sender import EmailSendError, delivery_mode, send_code
from auth.rate_limit import code_send_limiter, login_limiter
from auth.repository import (
    EmailTakenError,
    create_user,
    end_all_sessions,
    end_other_sessions,
    end_session,
    get_password_hash,
    get_user_for_login,
    set_password,
    start_session,
    update_profile,
)
from auth.security import (
    burn_password_check,
    email_error,
    hash_password,
    normalize_email,
    password_error,
    verify_password,
)
from database.models.email_code import (
    PURPOSE_LOGIN,
    PURPOSE_RESET,
    PURPOSE_SIGNUP,
    PURPOSE_SIGNUP_COMPLETE,
)
from database.models.user import ROLE_USER

router = APIRouter()

INVALID_CREDENTIALS = "Incorrect email or password."
CODE_MINUTES = int(CODE_TTL.total_seconds() // 60)
RESEND_SECONDS = int(RESEND_COOLDOWN.total_seconds())


def _client_ip(request: Request):
    return request.client.host if request.client else "unknown"


def _too_many(retry_after):
    minutes = max(1, round(retry_after / 60))
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=f"Too many attempts. Try again in about {minutes} minute{'s' if minutes != 1 else ''}.",
        headers={"Retry-After": str(retry_after)},
    )


def _send_code(email, purpose, payload=None):
    """Issues a code and emails it; maps failures to HTTP errors."""
    try:
        code = issue_code(email, purpose, payload)
    except CooldownError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Please wait {exc.retry_after} seconds before requesting another code.",
            headers={"Retry-After": str(exc.retry_after)},
        )
    try:
        send_code(email, code, purpose, minutes=CODE_MINUTES)
    except EmailSendError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="We couldn't send the email right now. Please try again in a moment.",
        )


def _check_send_quota(request):
    key = f"ip:{_client_ip(request)}"
    wait = code_send_limiter.retry_after(key)
    if wait:
        raise _too_many(wait)
    code_send_limiter.record_failure(key)  # counts every code sent from this IP


def _code_sent(email):
    return {
        "email": email,
        "expires_in": CODE_MINUTES * 60,
        "resend_in": RESEND_SECONDS,
        "delivery": delivery_mode(),
    }


def _code_error(exc):
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


# ---- Sign-up: details first, then confirm the email with a code -------------

@router.post("/register", response_model=CodeSent, status_code=status.HTTP_202_ACCEPTED)
def register(payload: RegisterRequest, request: Request):
    """Checks the details and emails a code. The account is created only by
    /register/verify, once the email is confirmed."""
    full_name = payload.full_name.strip()
    email = normalize_email(payload.email)
    if not full_name:
        raise HTTPException(status_code=422, detail="Full name is required.")
    problem = email_error(email) or password_error(payload.password)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    if get_user_for_login(email) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists. Sign in instead.",
        )

    _check_send_quota(request)
    # Only the hash of the password waits with the code, never the password.
    _send_code(email, PURPOSE_SIGNUP, {"full_name": full_name, "password_hash": hash_password(payload.password)})
    return _code_sent(email)


@router.post("/register/verify", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register_verify(payload: CodeVerify):
    email = normalize_email(payload.email)
    try:
        details = verify_code(email, PURPOSE_SIGNUP, payload.code)
    except CodeError as exc:
        raise _code_error(exc)
    return _create_account(email, details.get("full_name", ""), password_hash=details.get("password_hash"))


def _create_account(email, full_name, password=None, password_hash=None):
    try:
        # Role is fixed here, never taken from the request.
        user = create_user(email, full_name, password, role=ROLE_USER, password_hash=password_hash)
    except EmailTakenError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists. Sign in instead.",
        )
    return {"access_token": start_session(user["id"]), "user": user}


# ---- Continue with email: sign in (or sign up) with a code ------------------

@router.post("/email-code", response_model=CodeSent, status_code=status.HTTP_202_ACCEPTED)
def email_code_request(payload: EmailRequest, request: Request):
    """Emails a sign-in code. Sent whether or not an account exists, so this
    does not reveal which emails are registered."""
    email = normalize_email(payload.email)
    problem = email_error(email)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    _check_send_quota(request)
    _send_code(email, PURPOSE_LOGIN)
    return _code_sent(email)


@router.post("/email-code/verify", response_model=EmailCodeResult)
def email_code_verify(payload: CodeVerify):
    email = normalize_email(payload.email)
    try:
        verify_code(email, PURPOSE_LOGIN, payload.code)
    except CodeError as exc:
        raise _code_error(exc)

    account = get_user_for_login(email)
    if account is None:
        # The email is confirmed but has no account yet: finish sign-up.
        return {"status": "needs_profile", "signup_token": issue_token(email, PURPOSE_SIGNUP_COMPLETE)}
    if not account["is_active"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account has been deactivated. Contact an administrator.",
        )
    account.pop("password_hash")
    return {"status": "signed_in", "access_token": start_session(account["id"]), "user": account}


@router.post("/email-code/complete", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def email_code_complete(payload: CompleteSignup):
    email = normalize_email(payload.email)
    full_name = payload.full_name.strip()
    if not full_name:
        raise HTTPException(status_code=422, detail="Full name is required.")
    problem = password_error(payload.password)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    try:
        verify_code(email, PURPOSE_SIGNUP_COMPLETE, payload.signup_token)
    except CodeError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This sign-up link has expired. Start again with your email.",
        )
    return _create_account(email, full_name, password=payload.password)


# ---- Forgotten password -----------------------------------------------------

@router.post("/password-reset", response_model=CodeSent, status_code=status.HTTP_202_ACCEPTED)
def password_reset_request(payload: EmailRequest, request: Request):
    """Emails a reset code if an active account uses this email. The answer
    is the same either way, so it does not reveal which emails are registered."""
    email = normalize_email(payload.email)
    problem = email_error(email)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    _check_send_quota(request)

    account = get_user_for_login(email)
    if account is not None and account["is_active"]:
        try:
            _send_code(email, PURPOSE_RESET)
        except HTTPException as exc:
            # A cooldown would reveal the account exists; stay silent.
            if exc.status_code != status.HTTP_429_TOO_MANY_REQUESTS:
                raise
    return _code_sent(email)


@router.post("/password-reset/confirm", response_model=AuthResponse)
def password_reset_confirm(payload: PasswordResetConfirm):
    email = normalize_email(payload.email)
    problem = password_error(payload.new_password)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    try:
        verify_code(email, PURPOSE_RESET, payload.code)
    except CodeError as exc:
        raise _code_error(exc)

    account = get_user_for_login(email)
    if account is None or not account["is_active"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This code has expired. Request a new one.")

    set_password(account["id"], payload.new_password)
    # Whoever knew the old password is signed out everywhere.
    end_all_sessions(account["id"])
    login_limiter.reset(f"email:{email}")
    account.pop("password_hash")
    return {"access_token": start_session(account["id"]), "user": account}


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, request: Request):
    email = normalize_email(payload.email)
    keys = (f"ip:{_client_ip(request)}", f"email:{email}")

    wait = login_limiter.retry_after(*keys)
    if wait:
        raise _too_many(wait)

    account = get_user_for_login(email) if email else None
    if account is None:
        burn_password_check(payload.password)
        valid = False
    else:
        valid = verify_password(payload.password, account["password_hash"])

    if not valid:
        login_limiter.record_failure(*keys)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=INVALID_CREDENTIALS)

    # Only reveal deactivation to someone who knows the password.
    if not account["is_active"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account has been deactivated. Contact an administrator.",
        )

    login_limiter.reset(f"email:{email}")
    account.pop("password_hash")
    return {"access_token": start_session(account["id"]), "user": account}


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(token: str = Depends(get_bearer_token)):
    end_session(token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserOut)
def me(user: dict = Depends(get_current_user)):
    return user


@router.patch("/me", response_model=UserOut)
def update_me(changes: ProfileUpdate, user: dict = Depends(get_current_user)):
    full_name = changes.full_name.strip()
    if not full_name:
        raise HTTPException(status_code=422, detail="Name cannot be empty.")
    return update_profile(user["id"], full_name)


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    payload: PasswordChange,
    user: dict = Depends(get_current_user),
    token: str = Depends(get_bearer_token),
):
    """Needs the current password. Other browsers are signed out; this one stays signed in."""
    key = f"change-password:{user['id']}"
    wait = login_limiter.retry_after(key)
    if wait:
        raise _too_many(wait)

    if not verify_password(payload.current_password, get_password_hash(user["id"]) or ""):
        login_limiter.record_failure(key)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Your current password is incorrect.")
    problem = password_error(payload.new_password)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    if payload.new_password == payload.current_password:
        raise HTTPException(status_code=422, detail="Choose a password different from your current one.")

    login_limiter.reset(key)
    set_password(user["id"], payload.new_password)
    end_other_sessions(user["id"], token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/logout-others", status_code=status.HTTP_204_NO_CONTENT)
def logout_others(user: dict = Depends(get_current_user), token: str = Depends(get_bearer_token)):
    end_other_sessions(user["id"], token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
