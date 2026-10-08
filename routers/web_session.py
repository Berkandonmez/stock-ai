"""Host-only HTTPS cookies and strict origin checks for browser sessions."""
from datetime import datetime, timezone

from fastapi import HTTPException, Request, Response

from app_settings import CORS_ORIGINS

WEB_SESSION_COOKIE = "__Host-stock_ai_session"


def check_web_request(request: Request) -> None:
    # Never trust an arbitrary forwarded Origin/Host or accept a missing Origin.
    if (request.headers.get("origin") not in CORS_ORIGINS
            or request.headers.get("x-stock-web") != "1"):
        raise HTTPException(status_code=403, detail="Web isteği doğrulanamadı.")


def set_web_session(response: Response, result: dict) -> dict:
    expires_at = result["expires_at"]
    if isinstance(expires_at, str):
        expires_at = datetime.fromisoformat(expires_at)
    remaining = int((expires_at - datetime.now(timezone.utc)).total_seconds())
    response.set_cookie(
        key=WEB_SESSION_COOKIE, value=result["access_token"],
        max_age=max(0, remaining), expires=expires_at, path="/",
        secure=True, httponly=True, samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"
    return {"user": result["user"], "expires_at": expires_at}


def clear_web_session(response: Response) -> None:
    response.delete_cookie(
        key=WEB_SESSION_COOKIE, path="/", secure=True,
        httponly=True, samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"
