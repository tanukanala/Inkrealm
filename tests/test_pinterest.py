import os
import tempfile
import unittest
from uuid import uuid4
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

_TEST_DATA = tempfile.TemporaryDirectory()
os.environ["INKREALM_COMMUNITY_DB"] = os.path.join(_TEST_DATA.name, "community.sqlite3")
os.environ["INKREALM_STORE_PATH"] = os.path.join(_TEST_DATA.name, "store.json")
os.environ["INKREALM_USER_STORE_DIR"] = os.path.join(_TEST_DATA.name, "user_stores")

from app.main import _pinterest_pin_summary, app
from app.pinterest import (
    PINTEREST_REDIRECT_URI,
    PINTEREST_SESSION_COOKIE,
    PINTEREST_SCOPES,
    PinterestError,
    authorization_url,
    create_session,
    forget_session,
    session_exists,
)


def _signed_in_client(role: str = "author") -> TestClient:
    client = TestClient(app)
    response = client.post(
        "/signup",
        data={
            "display_name": "Pinterest Tester",
            "email": f"pinterest-{uuid4().hex}@example.com",
            "password": "test-password-123",
            "confirm_password": "test-password-123",
            "role": role,
        },
        follow_redirects=False,
    )
    if response.status_code != 303:
        client.close()
        raise AssertionError(f"Test account creation failed: {response.status_code} {response.text}")
    return client


class PinterestIntegrationTests(unittest.TestCase):
    def test_authorization_url_uses_read_only_scopes_and_state(self):
        parsed_url = urlparse(authorization_url("csrf-state"))
        params = parse_qs(parsed_url.query)

        self.assertEqual(parsed_url.scheme, "https")
        self.assertEqual(parsed_url.netloc, "www.pinterest.com")
        self.assertEqual(params["response_type"], ["code"])
        self.assertEqual(params["redirect_uri"], [PINTEREST_REDIRECT_URI])
        self.assertEqual(params["state"], ["csrf-state"])
        self.assertEqual(set(params["scope"][0].split(",")), set(PINTEREST_SCOPES))
        self.assertTrue(all(scope.endswith(":read") for scope in PINTEREST_SCOPES))

    def test_oauth_session_stores_tokens_only_in_memory(self):
        session_id, max_age = create_session(
            {
                "access_token": "access-token",
                "refresh_token": "refresh-token",
                "expires_in": 1800,
                "refresh_token_expires_in": 3600,
                "scope": "boards:read pins:read",
            }
        )
        try:
            self.assertTrue(session_exists(session_id))
            self.assertNotEqual(session_id, "access-token")
            self.assertEqual(max_age, 3600)
        finally:
            forget_session(session_id)
        self.assertFalse(session_exists(session_id))

    def test_oauth_session_rejects_missing_read_permissions(self):
        with self.assertRaises(PinterestError):
            create_session(
                {
                    "access_token": "access-token",
                    "refresh_token": "refresh-token",
                    "expires_in": 1800,
                    "scope": "boards:read",
                }
            )

    def test_pin_summary_links_to_original_pinterest_pin(self):
        summary = _pinterest_pin_summary(
            {
                "id": "12345",
                "title": "Lantern harbor",
                "media": {
                    "images": {
                        "small": {"url": "https://i.pinimg.com/small.jpg", "width": 100, "height": 100},
                        "large": {"url": "https://i.pinimg.com/large.jpg", "width": 800, "height": 600},
                    }
                },
            }
        )

        self.assertEqual(summary["image_url"], "https://i.pinimg.com/large.jpg")
        self.assertEqual(summary["source_url"], "https://www.pinterest.com/pin/12345/")

    def test_pinterest_api_requires_an_authorized_session(self):
        client = _signed_in_client()
        try:
            response = client.get("/pinterest/search?query=lantern")
        finally:
            client.close()

        self.assertEqual(response.status_code, 401)
        self.assertIn("Connect Pinterest", response.json()["detail"])

    def test_oauth_callback_sets_an_http_only_session_cookie(self):
        with (
            patch("app.main.pinterest_is_configured", return_value=True),
            patch("app.main.pinterest_authorization_url", return_value="https://www.pinterest.com/oauth/"),
            patch(
                "app.main.exchange_pinterest_code",
                new_callable=AsyncMock,
                return_value={
                    "access_token": "access-token",
                    "refresh_token": "refresh-token",
                    "expires_in": 1800,
                    "refresh_token_expires_in": 3600,
                    "scope": "boards:read pins:read",
                },
            ),
        ):
            client = _signed_in_client()
            connect = client.get("/pinterest/connect", follow_redirects=False)
            state = client.cookies.get("inkrealm_pinterest_state")
            self.assertEqual(connect.status_code, 302)
            self.assertIn("httponly", connect.headers["set-cookie"].lower())

            callback = client.get(
                f"/pinterest/callback?code=authorization-code&state={state}",
                follow_redirects=False,
            )
            session_id = client.cookies.get(PINTEREST_SESSION_COOKIE)
            try:
                self.assertEqual(callback.status_code, 303)
                self.assertTrue(session_exists(session_id))
                self.assertIn("httponly", callback.headers["set-cookie"].lower())
            finally:
                forget_session(session_id)
                client.close()

    def test_search_returns_live_data_without_cache(self):
        session_id, _ = create_session(
            {
                "access_token": "access-token",
                "refresh_token": "refresh-token",
                "expires_in": 1800,
                "scope": "boards:read pins:read",
            }
        )
        payload = {
            "items": [
                {
                    "id": "p-123",
                    "title": "Moonlit harbor",
                    "media": {"images": {"originals": {"url": "https://i.pinimg.com/pin.jpg"}}},
                }
            ]
        }
        with patch("app.main.pinterest_api_get", new_callable=AsyncMock, return_value=payload):
            client = _signed_in_client()
            client.cookies.set(PINTEREST_SESSION_COOKIE, session_id)
            try:
                response = client.get("/pinterest/search?query=moonlit+harbor")
            finally:
                client.close()
                forget_session(session_id)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(
            response.json()["items"][0]["source_url"],
            "https://www.pinterest.com/pin/p-123/",
        )


if __name__ == "__main__":
    unittest.main()
