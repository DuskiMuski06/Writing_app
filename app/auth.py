"""A password in front of the whole app, for when it runs on the internet.

Off unless WORLDBUILDER_PASSWORD is set, so running it on your own PC is
unchanged. When it is set, every page and API call needs a sign-in cookie,
which /login hands out for the right password. The cookie is signed with
WORLDBUILDER_SECRET (or, without one, a key made from the password, so
changing the password signs everyone out) and lasts 90 days.
"""

import asyncio
import hashlib
import hmac
import os
import time
from urllib.parse import quote

from fastapi import APIRouter, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.requests import HTTPConnection

from app.templating import templates

COOKIE = "wb_session"
MAX_AGE = 90 * 24 * 3600
# Reachable without signing in: the sign-in page itself, its styles, the icon,
# and a health check for the host.
_OPEN_PREFIXES = ("/login", "/logout", "/static/", "/favicon.svg", "/healthz")

router = APIRouter()


def password() -> str:
    return os.environ.get("WORLDBUILDER_PASSWORD", "")


def enabled() -> bool:
    return bool(password())


def _key() -> bytes:
    secret = os.environ.get("WORLDBUILDER_SECRET") or ("pw:" + password())
    return hashlib.sha256(secret.encode()).digest()


def _sign(issued: str) -> str:
    return hmac.new(_key(), issued.encode(), hashlib.sha256).hexdigest()


def make_token(now: float | None = None) -> str:
    issued = str(int(now if now is not None else time.time()))
    return f"{issued}.{_sign(issued)}"


def valid_token(token: str | None, now: float | None = None) -> bool:
    if not token or "." not in token:
        return False
    issued, signature = token.split(".", 1)
    if not issued.isdigit() or not hmac.compare_digest(signature, _sign(issued)):
        return False
    age = (now if now is not None else time.time()) - int(issued)
    return 0 <= age <= MAX_AGE


def _safe_next(target: str | None) -> str:
    # Only paths on this site, so the login can't be used to send someone elsewhere.
    if not target or not target.startswith("/") or target.startswith("//") or "\\" in target:
        return "/"
    return target


class LoginGate:
    """Turns away every request without a valid sign-in cookie (when enabled)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket") or not enabled():
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        if path.startswith(_OPEN_PREFIXES):
            return await self.app(scope, receive, send)
        request = HTTPConnection(scope)
        if valid_token(request.cookies.get(COOKIE)):
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            return await send({"type": "websocket.close", "code": 4401})
        if path.startswith("/api/") or scope.get("method") not in ("GET", "HEAD"):
            response = JSONResponse({"detail": "Sign in first."}, status_code=401)
        else:
            target = path + (f"?{scope['query_string'].decode()}" if scope.get("query_string") else "")
            response = RedirectResponse(f"/login?next={quote(target, safe='')}", status_code=303)
        return await response(scope, receive, send)


@router.get("/healthz")
def healthz():
    return {"ok": True}


@router.get("/login")
def login_page(request: Request, next: str = "/"):
    if not enabled() or valid_token(request.cookies.get(COOKIE)):
        return RedirectResponse(_safe_next(next), status_code=303)
    return templates.TemplateResponse(request, "login.html", {"next": _safe_next(next), "failed": False})


@router.post("/login")
async def login(request: Request, password_given: str = Form("", alias="password"), next: str = Form("/")):
    target = _safe_next(next)
    if not enabled():
        return RedirectResponse(target, status_code=303)
    if not hmac.compare_digest(password_given.encode(), password().encode()):
        await asyncio.sleep(1)  # slows down guessing
        return templates.TemplateResponse(request, "login.html", {"next": target, "failed": True}, status_code=401)
    response = RedirectResponse(target, status_code=303)
    response.set_cookie(COOKIE, make_token(), max_age=MAX_AGE, httponly=True, samesite="lax",
                        secure=request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https")
    return response


@router.get("/logout")
def logout():
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(COOKIE)
    return response
