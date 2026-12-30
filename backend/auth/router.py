"""Authentication endpoints — setup, login, refresh, logout, sessions."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session as OrmSession

from auth import service
from auth import registration
from auth.dependencies import client_ip, get_current_auth, user_agent
from auth.email import EmailDeliveryError, EmailNotConfigured
from auth.schemas import (
    AcceptInvitationRequest,
    ChangePasswordRequest,
    ChangePasswordResponse,
    LoginRequest,
    MeResponse,
    MembershipOut,
    ResendVerificationRequest,
    SessionInfo,
    SessionListResponse,
    SetupRequest,
    SignupRequest,
    SignupResponse,
    SimpleResponse,
    StatusResponse,
    TokenResponse,
    UserOut,
    VerifyEmailRequest,
    WorkspaceOut,
)
from auth.verification import VerificationError
from auth.security import (
    AUTH_COOKIE_PATH,
    CSRF_COOKIE_NAME,
    CSRF_HEADER_NAME,
    REFRESH_COOKIE_NAME,
    PasswordPolicyError,
    TokenError,
    auth_cookie_kwargs,
    csrf_matches,
)
from auth.service import AuthResult
from config.settings import settings
from db.base import get_db, get_optional_db
from db.models import Membership, User, Workspace

router = APIRouter(prefix="/auth", tags=["auth"])

_REFRESH_MAX_AGE = settings.refresh_token_days * 24 * 60 * 60


# ---------------------------------------------------------------------------
# Serialisation / cookie helpers
# ---------------------------------------------------------------------------


def _user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        name=user.name,
        email=user.email,
        email_verified=user.email_verified_at is not None,
        created_at=user.created_at,
    )


def _workspace_out(workspace: Workspace) -> WorkspaceOut:
    return WorkspaceOut(
        id=workspace.id,
        name=workspace.name,
        slug=workspace.slug,
        industry=workspace.industry,
    )


def _memberships_out(
    db: OrmSession, memberships: list[Membership]
) -> list[MembershipOut]:
    result: list[MembershipOut] = []
    for membership in memberships:
        workspace = db.get(Workspace, membership.workspace_id)
        if workspace is None:
            continue
        result.append(
            MembershipOut(
                workspace_id=workspace.id,
                workspace_name=workspace.name,
                role=membership.role,
            )
        )
    return result


def _token_response(db: OrmSession, result: AuthResult) -> TokenResponse:
    return TokenResponse(
        access_token=result.access_token,
        expires_in=result.expires_in,
        csrf_token=result.csrf_token,
        user=_user_out(result.user),
        workspace=_workspace_out(result.workspace),
        memberships=_memberships_out(db, result.memberships),
        role=result.role,
        permissions=result.permissions,
    )


def _set_auth_cookies(response: Response, result: AuthResult) -> None:
    # The httpOnly refresh token stays scoped to the auth endpoints.
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=result.refresh_token,
        httponly=True,
        **auth_cookie_kwargs(_REFRESH_MAX_AGE),
    )
    # The CSRF token must be readable by the SPA to be echoed back in the
    # X-CSRF-Token header, so it is scoped to "/" rather than /api/auth.
    csrf_kwargs = auth_cookie_kwargs(_REFRESH_MAX_AGE)
    csrf_kwargs["path"] = "/"
    # Expire any legacy /api/auth-scoped CSRF cookie left by earlier builds.
    legacy_kwargs = {"path": AUTH_COOKIE_PATH}
    if settings.cookie_domain:
        legacy_kwargs["domain"] = settings.cookie_domain
    response.delete_cookie(CSRF_COOKIE_NAME, **legacy_kwargs)
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=result.csrf_token,
        httponly=False,
        **csrf_kwargs,
    )


def _clear_auth_cookies(response: Response) -> None:
    delete_kwargs = {"path": AUTH_COOKIE_PATH}
    if settings.cookie_domain:
        delete_kwargs["domain"] = settings.cookie_domain
    response.delete_cookie(REFRESH_COOKIE_NAME, **delete_kwargs)
    csrf_delete_kwargs = {"path": "/"}
    if settings.cookie_domain:
        csrf_delete_kwargs["domain"] = settings.cookie_domain
    # Also clear the old /api/auth-scoped CSRF cookie from earlier sessions.
    response.delete_cookie(CSRF_COOKIE_NAME, **csrf_delete_kwargs)
    response.delete_cookie(CSRF_COOKIE_NAME, **delete_kwargs)


def _require_csrf(request: Request) -> None:
    cookie_value = request.cookies.get(CSRF_COOKIE_NAME)
    header_value = request.headers.get(CSRF_HEADER_NAME)
    if not csrf_matches(cookie_value, header_value):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "csrf_failed",
                "message": "Request could not be verified. Refresh and try again.",
            },
        )


def _limit_or_429(request: Request, key: str, limit: int) -> None:
    from auth.security import auth_rate_limiter

    if not auth_rate_limiter.allow(
        key, limit, settings.login_rate_window_seconds
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "rate_limited",
                "message": "Too many attempts. Please wait and try again.",
            },
            headers={"Retry-After": str(settings.login_rate_window_seconds)},
        )


def _refresh_cookie(request: Request) -> str | None:
    return request.cookies.get(REFRESH_COOKIE_NAME)


def _enforce_resend_cooldown(purpose: str, email: str) -> None:
    """Reject a second message for the same address/purpose too soon.

    The cooldown key is recorded for unknown addresses as well, so this does
    not reveal whether an account or invitation exists.
    """
    seconds = settings.resend_cooldown_seconds
    if seconds <= 0:
        return
    from auth.security import auth_rate_limiter

    if not auth_rate_limiter.allow(
        f"resend:cooldown:{purpose}:{email}", 1, seconds
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "resend_too_soon",
                "message": (
                    f"Please wait {seconds} seconds before requesting another code."
                ),
            },
            headers={"Retry-After": str(seconds)},
        )


# ---------------------------------------------------------------------------
# Status & first-run setup
# ---------------------------------------------------------------------------


@router.get("/status", response_model=StatusResponse)
def auth_status(db: OrmSession | None = Depends(get_optional_db)) -> StatusResponse:
    database_ready = db is not None
    users = 0
    if db is not None:
        try:
            users = service.user_count(db)
        except SQLAlchemyError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Database is unavailable.",
            ) from exc
    return StatusResponse(
        auth_required=settings.auth_required,
        database_ready=database_ready,
        setup_required=database_ready and users == 0,
        users_exist=users > 0,
    )


@router.post("/setup", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def first_run_setup(
    payload: SetupRequest,
    request: Request,
    response: Response,
    db: OrmSession = Depends(get_db),
) -> TokenResponse:
    import hmac as _hmac

    _limit_or_429(request, f"setup:{client_ip(request) or 'unknown'}", 10)
    expected_setup_token = (getattr(settings, "setup_bootstrap_token", "") or "").strip()
    if settings.is_production and not expected_setup_token:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "setup_disabled", "message": "First-run setup requires ESTATEIQ_SETUP_BOOTSTRAP_TOKEN in production."},
        )
    if expected_setup_token:
        provided = (request.headers.get("X-Setup-Token") or "").strip()
        if not provided or not _hmac.compare_digest(provided, expected_setup_token):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "invalid_setup_token", "message": "Valid setup bootstrap token required."},
            )
    try:
        result = service.create_first_owner(
            db,
            name=payload.name,
            email=payload.email,
            password=payload.password,
            workspace_name=payload.workspace_name,
            workspace_slug=payload.workspace_slug,
            ip_address=client_ip(request),
            user_agent=user_agent(request),
        )
    except PasswordPolicyError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "weak_password", "message": str(exc)},
        ) from exc
    except service.SetupUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "setup_completed", "message": str(exc)},
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "auth_not_configured", "message": str(exc)},
        ) from exc

    _set_auth_cookies(response, result)
    return _token_response(db, result)


# ---------------------------------------------------------------------------
# Public signup / email verification / invitation acceptance
# ---------------------------------------------------------------------------


def _signup_response(challenge: registration.VerificationChallenge) -> SignupResponse:
    return SignupResponse(
        email=challenge.email,
        purpose=challenge.purpose,
        expires_in=challenge.expires_in,
    )


@router.post("/signup", response_model=SignupResponse, status_code=status.HTTP_202_ACCEPTED)
def signup(
    payload: SignupRequest,
    request: Request,
    db: OrmSession = Depends(get_db),
) -> SignupResponse:
    _limit_or_429(
        request, f"signup:ip:{client_ip(request) or 'unknown'}", 10
    )
    try:
        challenge = registration.start_signup(
            db,
            name=payload.name,
            email=payload.email,
            password=payload.password,
            workspace_name=payload.workspace_name,
            ip_address=client_ip(request),
        )
    except registration.ResendTooSoon as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": exc.code, "message": exc.message},
            headers={"Retry-After": str(settings.resend_cooldown_seconds)},
        ) from exc
    except registration.EmailInUse as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except PasswordPolicyError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "weak_password", "message": str(exc)},
        ) from exc
    except EmailNotConfigured as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "email_not_configured", "message": str(exc)},
        ) from exc
    except EmailDeliveryError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "email_delivery_failed", "message": str(exc)},
        ) from exc
    return _signup_response(challenge)


@router.post("/verify-email", response_model=TokenResponse)
def verify_email(
    payload: VerifyEmailRequest,
    request: Request,
    response: Response,
    db: OrmSession = Depends(get_db),
) -> TokenResponse:
    email_key = service.normalize_email(payload.email)
    _limit_or_429(
        request, f"verify:ip:{client_ip(request) or 'unknown'}", 30
    )
    _limit_or_429(request, f"verify:email:{email_key}", 12)
    try:
        result = registration.verify_signup(
            db,
            email=payload.email,
            code=payload.code,
            ip_address=client_ip(request),
            user_agent=user_agent(request),
        )
    except VerificationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except registration.AlreadyVerified as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, "message": exc.message},
        ) from exc

    from auth.security import auth_rate_limiter

    auth_rate_limiter.reset(f"verify:email:{email_key}")
    _set_auth_cookies(response, result)
    return _token_response(db, result)


@router.post(
    "/resend-verification",
    response_model=SignupResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def resend_verification(
    payload: ResendVerificationRequest,
    request: Request,
    db: OrmSession = Depends(get_db),
) -> SignupResponse:
    email_key = service.normalize_email(payload.email)
    _limit_or_429(
        request, f"resend:ip:{client_ip(request) or 'unknown'}", 12
    )
    _limit_or_429(
        request,
        f"resend:email:{email_key}",
        settings.resend_rate_limit_per_email,
    )
    _enforce_resend_cooldown(payload.purpose, email_key)
    try:
        challenge = registration.resend_code(
            db,
            email=payload.email,
            purpose=payload.purpose,
            ip_address=client_ip(request),
        )
    except EmailNotConfigured as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "email_not_configured", "message": str(exc)},
        ) from exc
    except EmailDeliveryError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "email_delivery_failed", "message": str(exc)},
        ) from exc
    return _signup_response(challenge)


@router.post("/accept-invitation", response_model=TokenResponse)
def accept_invitation(
    payload: AcceptInvitationRequest,
    request: Request,
    response: Response,
    db: OrmSession = Depends(get_db),
) -> TokenResponse:
    email_key = service.normalize_email(payload.email)
    _limit_or_429(
        request, f"invite-accept:ip:{client_ip(request) or 'unknown'}", 20
    )
    _limit_or_429(request, f"invite-accept:email:{email_key}", 10)
    try:
        result = registration.accept_invitation(
            db,
            email=payload.email,
            code=payload.code,
            name=payload.name,
            password=payload.password,
            ip_address=client_ip(request),
            user_agent=user_agent(request),
        )
    except registration.InvitationNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except registration.MembershipExists as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except VerificationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except PasswordPolicyError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "weak_password", "message": str(exc)},
        ) from exc

    from auth.security import auth_rate_limiter

    auth_rate_limiter.reset(f"invite-accept:email:{email_key}")
    _set_auth_cookies(response, result)
    return _token_response(db, result)


# ---------------------------------------------------------------------------
# Login / refresh / logout
# ---------------------------------------------------------------------------


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: OrmSession = Depends(get_db),
) -> TokenResponse:
    ip = client_ip(request) or "unknown"
    email_key = service.normalize_email(payload.email)
    _limit_or_429(request, f"login:ip:{ip}", settings.login_rate_limit_per_ip)
    _limit_or_429(
        request, f"login:email:{email_key}", settings.login_rate_limit_per_email
    )

    try:
        result = service.login(
            db,
            email=payload.email,
            password=payload.password,
            workspace_id=payload.workspace_id,
            ip_address=client_ip(request),
            user_agent=user_agent(request),
        )
    except service.InvalidCredentials as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_credentials", "message": str(exc)},
        ) from exc
    except service.EmailNotVerified as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "email_not_verified", "message": str(exc)},
        ) from exc
    except service.MembershipUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "no_workspace", "message": str(exc)},
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "auth_not_configured", "message": str(exc)},
        ) from exc

    from auth.security import auth_rate_limiter

    auth_rate_limiter.reset(f"login:email:{email_key}")
    _set_auth_cookies(response, result)
    return _token_response(db, result)


@router.post("/refresh", response_model=TokenResponse)
def refresh(
    request: Request,
    response: Response,
    db: OrmSession = Depends(get_db),
) -> TokenResponse:
    raw_token = _refresh_cookie(request)
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "no_refresh", "message": "Sign in to continue."},
        )
    _require_csrf(request)

    try:
        result = service.rotate_refresh(
            db,
            raw_token=raw_token,
            ip_address=client_ip(request),
            user_agent=user_agent(request),
        )
    except TokenError as exc:
        _clear_auth_cookies(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc

    _set_auth_cookies(response, result)
    return _token_response(db, result)


@router.post("/logout", response_model=SimpleResponse)
def logout(
    request: Request,
    response: Response,
    db: OrmSession = Depends(get_db),
) -> SimpleResponse:
    raw_token = _refresh_cookie(request)
    if raw_token:
        _require_csrf(request)
        service.revoke_by_refresh_token(
            db, raw_token=raw_token, ip_address=client_ip(request)
        )
    _clear_auth_cookies(response)
    return SimpleResponse(success=True, message="Signed out.")


# ---------------------------------------------------------------------------
# Current identity / sessions / password
# ---------------------------------------------------------------------------


@router.get("/me", response_model=MeResponse)
def me(
    auth: service.AuthContext = Depends(get_current_auth),
    db: OrmSession = Depends(get_db),
) -> MeResponse:
    memberships = service.active_memberships(db, auth.user.id)
    return MeResponse(
        user=_user_out(auth.user),
        workspace=_workspace_out(auth.workspace),
        memberships=_memberships_out(db, memberships),
        role=auth.role,
        permissions=service.permission_list(auth.role),
    )


@router.get("/sessions", response_model=SessionListResponse)
def sessions(
    request: Request,
    auth: service.AuthContext = Depends(get_current_auth),
    db: OrmSession = Depends(get_db),
) -> SessionListResponse:
    records, current_hash = service.list_sessions(
        db, user_id=auth.user.id, current_token=_refresh_cookie(request)
    )
    return SessionListResponse(
        sessions=[
            SessionInfo(
                id=record.id,
                user_agent=record.user_agent,
                ip_address=record.ip_address,
                created_at=record.issued_at,
                last_used_at=record.last_used_at,
                expires_at=record.expires_at,
                current=bool(current_hash)
                and record.token_hash == current_hash,
            )
            for record in records
        ]
    )


@router.delete("/sessions/{session_id}", response_model=SimpleResponse)
def revoke_session(
    session_id: str,
    request: Request,
    auth: service.AuthContext = Depends(get_current_auth),
    db: OrmSession = Depends(get_db),
) -> SimpleResponse:
    revoked = service.revoke_session(
        db,
        user_id=auth.user.id,
        session_id=session_id,
        ip_address=client_ip(request),
    )
    if not revoked:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "session_not_found", "message": "Session not found."},
        )
    return SimpleResponse(success=True, message="Session revoked.")


@router.post("/change-password", response_model=ChangePasswordResponse)
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    auth: service.AuthContext = Depends(get_current_auth),
    db: OrmSession = Depends(get_db),
) -> ChangePasswordResponse:
    _limit_or_429(request, f"change_pw:ip:{client_ip(request) or 'unknown'}", 10)
    _limit_or_429(request, f"change_pw:user:{auth.user.id}", 5)
    try:
        revoked = service.change_password(
            db,
            user=auth.user,
            current_password=payload.current_password,
            new_password=payload.new_password,
            current_token=_refresh_cookie(request),
            ip_address=client_ip(request),
        )
    except service.InvalidCredentials as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "invalid_current_password", "message": str(exc)},
        ) from exc
    except PasswordPolicyError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "weak_password", "message": str(exc)},
        ) from exc
    return ChangePasswordResponse(success=True, revoked_sessions=revoked)
