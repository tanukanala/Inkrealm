import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx

from app import cloud
from app.community import CommunityPermissionError, add_comment, create_update, list_updates
from app.storage import load_store, save_store


class SupabaseBackendTests(unittest.TestCase):
    def setUp(self):
        self.previous = (
            cloud.BACKEND,
            cloud.SUPABASE_URL,
            cloud.SUPABASE_ANON_KEY,
            cloud.SUPABASE_SERVICE_ROLE_KEY,
        )
        cloud.BACKEND = "supabase"
        cloud.SUPABASE_URL = "https://project.example"
        cloud.SUPABASE_ANON_KEY = "test-anon-key"
        cloud.SUPABASE_SERVICE_ROLE_KEY = "test-service-role-key"

    def tearDown(self):
        (
            cloud.BACKEND,
            cloud.SUPABASE_URL,
            cloud.SUPABASE_ANON_KEY,
            cloud.SUPABASE_SERVICE_ROLE_KEY,
        ) = self.previous

    def _mock_client(self, handler):
        real_client = httpx.Client
        transport = httpx.MockTransport(handler)
        return patch(
            "app.cloud.httpx.Client",
            side_effect=lambda **kwargs: real_client(transport=transport, **kwargs),
        )

    def test_workspace_round_trips_through_private_supabase_record(self):
        user_id = str(uuid4())
        requests = []

        def respond(request):
            requests.append(request)
            if request.method == "GET":
                return httpx.Response(200, json=[])
            return httpx.Response(201)

        with self._mock_client(respond):
            workspace = load_store(user_id)
            save_store(*workspace, workspace_id=user_id)

        self.assertEqual(len(requests), 3)
        self.assertEqual(requests[0].url.path, "/rest/v1/inkrealm_workspaces")
        self.assertEqual(requests[0].url.params["user_id"], f"eq.{user_id}")
        self.assertEqual(requests[0].headers["apikey"], "test-service-role-key")
        self.assertEqual(requests[1].headers["prefer"], "resolution=merge-duplicates,return=minimal")
        saved = requests[2].read()
        self.assertIn(b'"sticky_notes"', saved)

    def test_cloud_community_feed_persists_posts_and_enforces_reply_roles(self):
        post_id = str(uuid4())
        post_role = "author"
        requests = []

        def respond(request):
            nonlocal post_role
            requests.append(request)
            if request.method == "POST":
                return httpx.Response(201)
            if request.url.path.endswith("/inkrealm_comments"):
                return httpx.Response(
                    200,
                    json=[
                        {
                            "id": str(uuid4()),
                            "update_id": post_id,
                            "role": "reader",
                            "display_name": "Reader One",
                            "body": "A helpful reply",
                            "created_at": "2025-01-01T12:00:00Z",
                        }
                    ],
                )
            if request.url.params.get("id"):
                return httpx.Response(200, json=[{"author_role": post_role}])
            return httpx.Response(
                200,
                json=[
                    {
                        "id": post_id,
                        "user_id": str(uuid4()),
                        "author_role": post_role,
                        "display_name": "Author One",
                        "title": "A new chapter",
                        "body": "Draft is ready.",
                        "created_at": "2025-01-01T11:00:00Z",
                    }
                ],
            )

        with self._mock_client(respond):
            create_update(str(uuid4()), "author", " A new chapter ", " Draft is ready. ", "Author One")
            feed = list_updates("reader")
            self.assertTrue(feed[0]["can_comment"])
            self.assertEqual(feed[0]["comments"][0]["display_name"], "Reader One")
            add_comment(post_id, str(uuid4()), "reader", "A helpful reply", "Reader One")

            post_role = "reader"
            with self.assertRaises(CommunityPermissionError):
                add_comment(post_id, str(uuid4()), "reader", "Not allowed", "Reader Two")

        writes = [request for request in requests if request.method == "POST"]
        self.assertEqual(len(writes), 2)
        self.assertEqual(writes[0].url.path, "/rest/v1/inkrealm_updates")
        self.assertEqual(writes[1].url.path, "/rest/v1/inkrealm_comments")

    def test_cloud_auth_errors_are_not_reported_as_success(self):
        def fail(request):
            return httpx.Response(
                503,
                json={"message": "temporarily unavailable"},
                request=request,
            )

        with self._mock_client(fail):
            with self.assertRaises(cloud.CloudServiceError) as error:
                cloud.sign_in("reader@example.com", "a-valid-length-password")
        self.assertEqual(error.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
