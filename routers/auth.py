from typing import Annotated

import os
import re

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi import Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, EmailStr, SecretStr, field_validator
from sqlalchemy.exc import SQLAlchemyError

from database.connection import SessionLocal
from repositories.request_limit_repository import (
    request_limit_repository,
)

from services.auth_service import (
    AuthContext, InvalidCredentials, RegistrationConflict, auth_service,
)
from routers.web_session import (
    WEB_SESSION_COOKIE, check_web_request, clear_web_session, set_web_session,
)


router = APIRouter(prefix="/auth", tags=["Authentication"])
bearer = HTTPBearer(auto_error=False)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    password: SecretStr

    @field_validator("email")
    @classmethod
    def validate_email_length(cls, value):
        if len(str(value)) > 255:
            raise ValueError("E-posta çok uzun.")
        return value

    @field_validator("password")
    @classmethod
    def validate_password_length(cls, value):
        if not 1 <= len(value.get_secret_value()) <= 128:
            raise ValueError("Şifre uzunluğu geçersiz.")
        return value


class RegisterRequest(LoginRequest):
    @field_validator("password")
    @classmethod
    def validate_registration_password(cls, value):
        if len(value.get_secret_value()) < 12:
            raise ValueError("Şifre en az 12 karakter olmalı.")
        return value


def unauthorized():
    return HTTPException(
        status_code=401,
        detail="Giriş gerekli veya oturum geçersiz.",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def require_auth(
    request: Request,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(bearer)
    ],
) -> AuthContext:
    if credentials is not None and credentials.scheme.lower() == "bearer":
        token = credentials.credentials
    else:
        token = request.cookies.get(WEB_SESSION_COOKIE)
        if not token:
            raise unauthorized()
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            check_web_request(request)
    try:
        return await auth_service.authenticate(token)
    except InvalidCredentials as error:
        raise unauthorized() from error


async def require_user_owner(
    user_id: int,
    context: Annotated[AuthContext, Depends(require_auth)],
):
    if context.user_id != user_id:
        raise HTTPException(status_code=403, detail="Bu kullanıcıya erişemezsiniz.")
    return context


async def require_admin(
    context: Annotated[AuthContext, Depends(require_auth)],
) -> AuthContext:
    raw_ids = os.getenv("ADMIN_USER_IDS", "").strip()
    parts = [part.strip() for part in raw_ids.split(",")]

    valid_config = bool(raw_ids) and all(
        re.fullmatch(r"[1-9][0-9]*", part)
        for part in parts
    )

    if not valid_config or context.user_id not in {
        int(part) for part in parts
    }:
        raise HTTPException(
            status_code=403,
            detail="Bu işlem için yönetici yetkisi gerekiyor.",
        )

    return context


async def enforce_request_limit(
    scope: str,
    identity: str,
    limit: int,
    window_seconds: int,
):
    try:
        async with SessionLocal() as session:
            async with session.begin():
                retry_after = await request_limit_repository.consume(
                    session=session,
                    scope=scope,
                    identity=identity,
                    limit=limit,
                    window_seconds=window_seconds,
                )

    except (SQLAlchemyError, OSError) as error:
        # Sayaç çalışmıyorsa sınırı sessizce devre dışı bırakma.
        raise HTTPException(
            status_code=503,
            detail="İşlem şu an kullanılamıyor. Biraz sonra tekrar dene.",
            headers={
                "Retry-After": "5",
                "Cache-Control": "no-store",
            },
        ) from error

    if retry_after:
        raise HTTPException(
            status_code=429,
            detail=f"Çok fazla istek. {retry_after} saniye sonra tekrar dene.",
            headers={
                "Retry-After": str(retry_after),
                "Cache-Control": "no-store",
            },
        )


def request_client_identity(request: Request) -> str:
    if request.client is None:
        raise HTTPException(
            status_code=503,
            detail="İstemci adresi belirlenemedi.",
        )
    return request.client.host


async def limit_login(request: Request):
    await enforce_request_limit(
        "login",
        request_client_identity(request),
        limit=10,
        window_seconds=60,
    )


async def limit_registration(request: Request):
    await enforce_request_limit(
        "registration",
        request_client_identity(request),
        limit=3,
        window_seconds=600,
    )


async def limit_stock_sync(
    context: Annotated[AuthContext, Depends(require_auth)],
):
    await enforce_request_limit(
        "stock_sync",
        str(context.user_id),
        limit=10,
        window_seconds=60,
    )


def no_store(response: Response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"


@router.post(
    "/register",
    status_code=201,
    dependencies=[Depends(limit_registration)],
)
async def register(data: RegisterRequest, response: Response):
    no_store(response)
    try:
        return await auth_service.register(
            str(data.email), data.password.get_secret_value()
        )
    except RegistrationConflict as error:
        raise HTTPException(
            status_code=409,
            detail="Bu e-postayla kayıt tamamlanamadı. Giriş veya hesap kurtarma gerekir.",
        ) from error


@router.post(
    "/login",
    dependencies=[Depends(limit_login)],
)
async def login(data: LoginRequest, response: Response):
    no_store(response)
    try:
        return await auth_service.login(
            str(data.email), data.password.get_secret_value()
        )
    except InvalidCredentials as error:
        raise unauthorized() from error


@router.get("/me")
async def me(response: Response,
             context: Annotated[AuthContext, Depends(require_auth)]):
    no_store(response)
    return {"id": context.user_id, "email": context.email}


@router.post("/logout", status_code=204)
async def logout(context: Annotated[AuthContext, Depends(require_auth)]):
    await auth_service.logout(context)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post("/web/register", status_code=201,
             dependencies=[Depends(check_web_request), Depends(limit_registration)])
async def web_register(data: RegisterRequest, response: Response):
    no_store(response)
    try:
        result = await auth_service.register(
            str(data.email), data.password.get_secret_value()
        )
    except RegistrationConflict as error:
        raise HTTPException(status_code=409,
                            detail="Bu e-postayla kayıt tamamlanamadı.") from error
    return set_web_session(response, result)


@router.post("/web/login",
             dependencies=[Depends(check_web_request), Depends(limit_login)])
async def web_login(data: LoginRequest, response: Response):
    no_store(response)
    try:
        result = await auth_service.login(
            str(data.email), data.password.get_secret_value()
        )
    except InvalidCredentials as error:
        raise unauthorized() from error
    return set_web_session(response, result)


async def require_web_auth(request: Request) -> AuthContext:
    token = request.cookies.get(WEB_SESSION_COOKIE)
    if not token:
        raise unauthorized()
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        check_web_request(request)
    try:
        return await auth_service.authenticate(token)
    except InvalidCredentials as error:
        raise unauthorized() from error


@router.get("/web/session")
async def web_session(response: Response,
                      context: Annotated[AuthContext, Depends(require_web_auth)]):
    no_store(response)
    return {"user": {"id": context.user_id, "email": context.email},
            "expires_at": context.expires_at}


@router.post("/web/logout", status_code=204,
             dependencies=[Depends(check_web_request)])
async def web_logout(request: Request):
    # Idempotent: also clears a cookie for an already expired/revoked session.
    token = request.cookies.get(WEB_SESSION_COOKIE)
    if token:
        try:
            context = await auth_service.authenticate(token)
        except InvalidCredentials:
            pass
        else:
            await auth_service.logout(context)
    response = Response(status_code=204)
    clear_web_session(response)
    return response
