import logging
import os
from typing import Any
from urllib.parse import quote

import httpx

logger = logging.getLogger(__name__)

_RUNNING_ON_CLOUD_RUN = bool(os.getenv("K_SERVICE"))
BACKEND = os.getenv(
    "INKREALM_STORAGE_BACKEND",
    "supabase" if _RUNNING_ON_CLOUD_RUN else "local",
).strip().lower()
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY", "")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
PUBLIC_APP_URL = os.getenv("INKREALM_PUBLIC_URL", "").rstrip("/")


class CloudServiceError(RuntimeError):
    def __init__(self, status_code: int, path: str):
        super().__init__(f"Cloud service request failed for {path} (HTTP {status_code}).")
        self.status_code = status_code


def is_enabled() -> bool:
    return BACKEND == "supabase"


def validate_configuration() -> None:
    if BACKEND not in {"local", "supabase"}:
        raise RuntimeError("INKREALM_STORAGE_BACKEND must be 'local' or 'supabase'.")
    if is_enabled() and not all(
        (SUPABASE_URL, SUPABASE_ANON_KEY, SUPABASE_SERVICE_ROLE_KEY)
    ):
        raise RuntimeError(
            "Supabase mode requires SUPABASE_URL, SUPABASE_ANON_KEY, and "
            "SUPABASE_SERVICE_ROLE_KEY."
        )


def _request(
    method: str,
    path: str,
    *,
    json: dict[str, Any] | None = None,
    params: dict[str, str] | None = None,
    access_token: str | None = None,
    service_role: bool = False,
    prefer: str | None = None,
) -> Any:
    api_key = SUPABASE_SERVICE_ROLE_KEY if service_role else SUPABASE_ANON_KEY
    headers = {"apikey": api_key, "Accept": "application/json"}
    if json is not None:
        headers["Content-Type"] = "application/json"
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"
    elif service_role:
        headers["Authorization"] = f"Bearer {SUPABASE_SERVICE_ROLE_KEY}"
    if prefer:
        headers["Prefer"] = prefer
    try:
        with httpx.Client(timeout=15) as client:
            response = client.request(
                method,
                f"{SUPABASE_URL}{path}",
                headers=headers,
                json=json,
                params=params,
            )
    except httpx.RequestError as error:
        logger.error("Supabase request could not reach %s.", path)
        raise CloudServiceError(503, path) from error

    if response.is_error:
        logger.warning("Supabase request to %s returned HTTP %s.", path, response.status_code)
        raise CloudServiceError(response.status_code, path)
    if not response.content:
        return None
    try:
        return response.json()
    except ValueError as error:
        logger.error("Supabase returned invalid JSON for %s.", path)
        raise CloudServiceError(502, path) from error


def _auth_response(path: str, payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise CloudServiceError(502, path)
    return payload


def sign_up(email: str, password: str, display_name: str) -> dict[str, Any]:
    path = "/auth/v1/signup"
    return _auth_response(
        path,
        _request(
            "POST",
            path,
            params={"redirect_to": f"{PUBLIC_APP_URL}/login?verified=1"} if PUBLIC_APP_URL else None,
            json={
                "email": email.strip().casefold(),
                "password": password,
                "data": {"display_name": display_name.strip()},
            },
        ),
    )


def sign_in(email: str, password: str) -> dict[str, Any]:
    path = "/auth/v1/token"
    return _auth_response(
        path,
        _request(
            "POST",
            path,
            params={"grant_type": "password"},
            json={"email": email.strip().casefold(), "password": password},
        ),
    )


def refresh_session(refresh_token: str) -> dict[str, Any]:
    path = "/auth/v1/token"
    return _auth_response(
        path,
        _request(
            "POST",
            path,
            params={"grant_type": "refresh_token"},
            json={"refresh_token": refresh_token},
        ),
    )


def sign_out(access_token: str) -> None:
    _request("POST", "/auth/v1/logout", access_token=access_token)


def get_authenticated_user(access_token: str) -> dict[str, Any] | None:
    try:
        user = _request("GET", "/auth/v1/user", access_token=access_token)
    except CloudServiceError as error:
        if error.status_code == 401:
            return None
        raise
    return _auth_response("/auth/v1/user", user)


def _workspace_path() -> str:
    return "/rest/v1/inkrealm_workspaces"


def load_workspace(user_id: str) -> dict[str, Any] | None:
    result = _request(
        "GET",
        _workspace_path(),
        params={
            "select": "payload",
            "user_id": f"eq.{quote(user_id, safe='')}",
            "limit": "1",
        },
        service_role=True,
    )
    if not isinstance(result, list):
        raise CloudServiceError(502, "/rest/v1/inkrealm_workspaces")
    if not result:
        return None
    payload = result[0].get("payload") if isinstance(result[0], dict) else None
    if not isinstance(payload, dict):
        raise CloudServiceError(502, "/rest/v1/inkrealm_workspaces")
    return payload


def save_workspace(user_id: str, payload: dict[str, Any]) -> None:
    _request(
        "POST",
        _workspace_path(),
        params={"on_conflict": "user_id"},
        json={"user_id": user_id, "payload": payload},
        service_role=True,
        prefer="resolution=merge-duplicates,return=minimal",
    )


def insert_update(
    user_id: str,
    role: str,
    display_name: str,
    title: str,
    body: str,
) -> None:
    _request(
        "POST",
        "/rest/v1/inkrealm_updates",
        json={
            "user_id": user_id,
            "author_role": role,
            "display_name": display_name,
            "title": title,
            "body": body,
        },
        service_role=True,
    )


def list_updates(limit: int) -> list[dict[str, Any]]:
    updates = _request(
        "GET",
        "/rest/v1/inkrealm_updates",
        params={
            "select": "id,user_id,author_role,display_name,title,body,created_at",
            "order": "created_at.desc",
            "limit": str(limit),
        },
        service_role=True,
    )
    if not isinstance(updates, list):
        raise CloudServiceError(502, "/rest/v1/inkrealm_updates")
    if any(not isinstance(row, dict) or not isinstance(row.get("id"), str) for row in updates):
        raise CloudServiceError(502, "/rest/v1/inkrealm_updates")
    update_ids = [row["id"] for row in updates if isinstance(row.get("id"), str)]
    comments: list[dict[str, Any]] = []
    if update_ids:
        comments_result = _request(
            "GET",
            "/rest/v1/inkrealm_comments",
            params={
                "select": "id,update_id,role,display_name,body,created_at",
                "update_id": "in.(" + ",".join(update_ids) + ")",
                "order": "created_at.asc",
            },
            service_role=True,
        )
        if not isinstance(comments_result, list):
            raise CloudServiceError(502, "/rest/v1/inkrealm_comments")
        if any(not isinstance(comment, dict) for comment in comments_result):
            raise CloudServiceError(502, "/rest/v1/inkrealm_comments")
        comments = comments_result
    comments_by_update: dict[str, list[dict[str, Any]]] = {
        row["id"]: [] for row in updates if isinstance(row.get("id"), str)
    }
    for comment in comments:
        update_id = comment.get("update_id")
        if update_id in comments_by_update:
            comments_by_update[update_id].append(comment)
    for update in updates:
        update["comments"] = comments_by_update.get(update.get("id"), [])
    return updates


def get_update_role(update_id: str) -> str | None:
    result = _request(
        "GET",
        "/rest/v1/inkrealm_updates",
        params={
            "select": "author_role",
            "id": f"eq.{quote(update_id, safe='')}",
            "limit": "1",
        },
        service_role=True,
    )
    if not isinstance(result, list) or not result:
        return None
    if not isinstance(result[0], dict):
        raise CloudServiceError(502, "/rest/v1/inkrealm_updates")
    role = result[0].get("author_role")
    return role if isinstance(role, str) else None


def insert_comment(
    update_id: str,
    user_id: str,
    role: str,
    display_name: str,
    body: str,
) -> None:
    _request(
        "POST",
        "/rest/v1/inkrealm_comments",
        json={
            "update_id": update_id,
            "user_id": user_id,
            "role": role,
            "display_name": display_name,
            "body": body,
        },
        service_role=True,
    )
