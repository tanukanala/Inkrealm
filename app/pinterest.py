import os
import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx

PINTEREST_CLIENT_ID = os.getenv("PINTEREST_APP_ID", "")
PINTEREST_CLIENT_SECRET = os.getenv("PINTEREST_APP_SECRET", "")
PINTEREST_REDIRECT_URI = os.getenv(
    "PINTEREST_REDIRECT_URI",
    "http://127.0.0.1:8000/pinterest/callback",
)
PINTEREST_SCOPES = ("boards:read", "pins:read")
PINTEREST_OAUTH_URL = "https://www.pinterest.com/oauth/"
PINTEREST_API_URL = "https://api.pinterest.com/v5"
PINTEREST_SESSION_COOKIE = "inkrealm_pinterest_session"


class PinterestError(Exception):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


@dataclass
class PinterestTokens:
    access_token: str
    refresh_token: str
    expires_at: float
    session_expires_at: float


_sessions: dict[str, PinterestTokens] = {}


def is_configured() -> bool:
    return bool(PINTEREST_CLIENT_ID and PINTEREST_CLIENT_SECRET)


def authorization_url(state: str) -> str:
    return PINTEREST_OAUTH_URL + "?" + urlencode(
        {
            "client_id": PINTEREST_CLIENT_ID,
            "redirect_uri": PINTEREST_REDIRECT_URI,
            "response_type": "code",
            "scope": ",".join(PINTEREST_SCOPES),
            "state": state,
        }
    )


def create_session(token_response: dict) -> tuple[str, int]:
    access_token = token_response.get("access_token")
    refresh_token = token_response.get("refresh_token")
    expires_in = token_response.get("expires_in")
    if (
        not isinstance(access_token, str)
        or not isinstance(refresh_token, str)
        or not isinstance(expires_in, int)
        or expires_in <= 0
    ):
        raise PinterestError("Pinterest returned an incomplete authorization response.")

    granted_scopes = token_response.get("scope")
    if isinstance(granted_scopes, str):
        granted = set(granted_scopes.replace(",", " ").split())
        missing = set(PINTEREST_SCOPES) - granted
        if missing:
            raise PinterestError(
                "Pinterest did not grant the read permissions needed to search Pins and view boards.",
                status_code=403,
            )

    cookie_max_age = token_response.get("refresh_token_expires_in", 60 * 24 * 60 * 60)
    if not isinstance(cookie_max_age, int) or cookie_max_age <= 0:
        cookie_max_age = 60 * 24 * 60 * 60
    cookie_max_age = min(cookie_max_age, 60 * 24 * 60 * 60)
    session_id = secrets.token_urlsafe(32)
    now = time.time()
    _sessions[session_id] = PinterestTokens(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_at=now + expires_in,
        session_expires_at=now + cookie_max_age,
    )
    return session_id, cookie_max_age


def session_exists(session_id: str | None) -> bool:
    if not session_id:
        return False
    tokens = _sessions.get(session_id)
    if tokens is None:
        return False
    if tokens.session_expires_at <= time.time():
        forget_session(session_id)
        return False
    return True


def session_cookie_max_age(session_id: str) -> int:
    tokens = _sessions.get(session_id)
    if tokens is None:
        return 0
    return max(0, int(tokens.session_expires_at - time.time()))


def forget_session(session_id: str | None) -> PinterestTokens | None:
    if not session_id:
        return None
    return _sessions.pop(session_id, None)


async def _post_token(data: dict[str, str]) -> dict:
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(
                f"{PINTEREST_API_URL}/oauth/token",
                data=data,
                auth=(PINTEREST_CLIENT_ID, PINTEREST_CLIENT_SECRET),
            )
    except httpx.RequestError as error:
        raise PinterestError("Could not reach Pinterest to authorize this connection.") from error

    if response.is_error:
        status_code = response.status_code if 400 <= response.status_code < 500 else 502
        raise PinterestError(
            f"Pinterest authorization failed (HTTP {response.status_code}). Check the app credentials and registered redirect URI.",
            status_code=status_code,
        )
    try:
        token_response = response.json()
    except ValueError as error:
        raise PinterestError("Pinterest returned an invalid authorization response.") from error
    if not isinstance(token_response, dict):
        raise PinterestError("Pinterest returned an invalid authorization response.")
    return token_response


async def exchange_code(code: str) -> dict:
    return await _post_token(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": PINTEREST_REDIRECT_URI,
        }
    )


async def _refresh_session(session_id: str, force: bool = False) -> str:
    tokens = _sessions.get(session_id)
    if tokens is None or not session_exists(session_id):
        raise PinterestError("Connect Pinterest to continue.", status_code=401)
    if not force and tokens.expires_at > time.time() + 60:
        return tokens.access_token

    try:
        token_response = await _post_token(
            {
                "grant_type": "refresh_token",
                "refresh_token": tokens.refresh_token,
            }
        )
    except PinterestError as error:
        if error.status_code in (400, 401):
            forget_session(session_id)
            raise PinterestError(
                "Pinterest authorization expired. Reconnect your Pinterest account.",
                status_code=401,
            ) from error
        raise

    access_token = token_response.get("access_token")
    refresh_token = token_response.get("refresh_token", tokens.refresh_token)
    expires_in = token_response.get("expires_in")
    if (
        not isinstance(access_token, str)
        or not isinstance(refresh_token, str)
        or not isinstance(expires_in, int)
        or expires_in <= 0
    ):
        forget_session(session_id)
        raise PinterestError(
            "Pinterest authorization expired. Reconnect your Pinterest account.",
            status_code=401,
        )
    tokens.access_token = access_token
    tokens.refresh_token = refresh_token
    tokens.expires_at = time.time() + expires_in
    refresh_expires_in = token_response.get("refresh_token_expires_in")
    if isinstance(refresh_expires_in, int) and refresh_expires_in > 0:
        tokens.session_expires_at = time.time() + min(refresh_expires_in, 60 * 24 * 60 * 60)
    return tokens.access_token


async def api_get(
    session_id: str,
    endpoint: str,
    params: dict[str, str | int],
) -> dict:
    access_token = await _refresh_session(session_id)
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(
                f"{PINTEREST_API_URL}/{endpoint.lstrip('/')}",
                params=params,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if response.status_code == 401:
                access_token = await _refresh_session(session_id, force=True)
                response = await client.get(
                    f"{PINTEREST_API_URL}/{endpoint.lstrip('/')}",
                    params=params,
                    headers={"Authorization": f"Bearer {access_token}"},
                )
    except httpx.RequestError as error:
        raise PinterestError("Could not reach Pinterest. Please try again.") from error

    if response.status_code == 401:
        forget_session(session_id)
        raise PinterestError("Pinterest authorization expired. Reconnect your account.", status_code=401)
    if response.is_error:
        raise PinterestError(
            f"Pinterest returned HTTP {response.status_code}. Check your granted access and board permissions.",
            status_code=response.status_code if response.status_code in (401, 403, 429) else 502,
        )
    try:
        payload = response.json()
    except ValueError as error:
        raise PinterestError("Pinterest returned an invalid API response.") from error
    if not isinstance(payload, dict):
        raise PinterestError("Pinterest returned an invalid API response.")
    return payload


async def revoke_tokens(tokens: PinterestTokens) -> str | None:
    failures: list[int] = []
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            for token in (tokens.access_token, tokens.refresh_token):
                response = await client.post(
                    f"{PINTEREST_API_URL}/oauth/token/revoke",
                    data={"token": token},
                    auth=(PINTEREST_CLIENT_ID, PINTEREST_CLIENT_SECRET),
                )
                if response.is_error:
                    failures.append(response.status_code)
    except httpx.RequestError:
        return "Pinterest could not be reached to revoke tokens; disconnecting locally succeeded."
    if failures:
        return f"Pinterest could not revoke all tokens (HTTP {failures[0]})."
    return None
