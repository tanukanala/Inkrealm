import os
import tempfile
import unittest
from uuid import uuid4

from fastapi.testclient import TestClient

_TEST_DATA = tempfile.TemporaryDirectory()
os.environ["INKREALM_COMMUNITY_DB"] = os.path.join(_TEST_DATA.name, "community.sqlite3")
os.environ["INKREALM_STORE_PATH"] = os.path.join(_TEST_DATA.name, "store.json")
os.environ["INKREALM_USER_STORE_DIR"] = os.path.join(_TEST_DATA.name, "user_stores")

from app.community import get_session, list_updates
from app.main import ACCOUNT_SESSION_COOKIE, app
from app.storage import load_store


def _new_account(role: str = "author") -> TestClient:
    client = TestClient(app)
    response = client.post(
        "/signup",
        data={
            "display_name": f"Member {uuid4().hex[:6]}",
            "email": f"member-{uuid4().hex}@example.com",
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


class AccountAndCommunityTests(unittest.TestCase):
    def test_workspace_data_is_private_and_community_updates_are_shared(self):
        first = _new_account()
        second = _new_account()
        unique_note = f"private-note-{uuid4().hex}"
        shared_title = f"shared-title-{uuid4().hex}"
        try:
            first.post("/notes", data={"text": unique_note, "color": "amber"})
            first.post(
                "/updates",
                data={"title": shared_title, "body": "A shared community update"},
                follow_redirects=False,
            )

            first_page = first.get("/author")
            second_page = second.get("/author")
            self.assertEqual(first_page.status_code, 200)
            self.assertEqual(second_page.status_code, 200)
            self.assertIn(unique_note, first_page.text)
            self.assertNotIn(unique_note, second_page.text)
            self.assertIn(shared_title, second_page.text)
        finally:
            first.close()
            second.close()

    def test_comment_permissions_follow_author_and_reader_artist_rules(self):
        author = _new_account("author")
        reader = _new_account("reader")
        artist = _new_account("artist")
        author_title = f"author-post-{uuid4().hex}"
        reader_title = f"reader-post-{uuid4().hex}"
        try:
            author.post(
                "/updates",
                data={"title": author_title, "body": "An author update"},
                follow_redirects=False,
            )
            author_post = next(post for post in list_updates("author") if post["title"] == author_title)

            accepted_reader_reply = reader.post(
                f"/updates/{author_post['id']}/comments",
                data={"body": "Reader feedback"},
                follow_redirects=False,
            )
            self.assertEqual(accepted_reader_reply.status_code, 303)
            accepted_artist_reply = artist.post(
                f"/updates/{author_post['id']}/comments",
                data={"body": "Cover artist feedback"},
                follow_redirects=False,
            )
            self.assertEqual(accepted_artist_reply.status_code, 303)

            reader.post(
                "/updates",
                data={"title": reader_title, "body": "A reader update"},
                follow_redirects=False,
            )
            reader_post = next(post for post in list_updates("author") if post["title"] == reader_title)
            denied_reader_reply = reader.post(
                f"/updates/{reader_post['id']}/comments",
                data={"body": "Readers cannot reply to reader posts"},
                follow_redirects=False,
            )
            self.assertEqual(denied_reader_reply.status_code, 403)

            accepted_author_reply = author.post(
                f"/updates/{reader_post['id']}/comments",
                data={"body": "Author reply"},
                follow_redirects=False,
            )
            self.assertEqual(accepted_author_reply.status_code, 303)
            denied_author_reply = author.post(
                f"/updates/{author_post['id']}/comments",
                data={"body": "Authors cannot reply to author posts"},
                follow_redirects=False,
            )
            self.assertEqual(denied_author_reply.status_code, 403)
        finally:
            author.close()
            reader.close()
            artist.close()

    def test_login_reuses_account_with_another_workspace_and_protects_views(self):
        anonymous = TestClient(app)
        protected_response = anonymous.get("/author", follow_redirects=False)
        self.assertEqual(protected_response.status_code, 303)
        self.assertEqual(protected_response.headers["location"], "/login")
        anonymous.close()

        email = f"role-switch-{uuid4().hex}@example.com"
        client = TestClient(app)
        signup = client.post(
            "/signup",
            data={
                "display_name": "Role Switcher",
                "email": email,
                "password": "test-password-123",
                "confirm_password": "test-password-123",
                "role": "author",
            },
            follow_redirects=False,
        )
        self.assertEqual(signup.status_code, 303)
        client.post("/logout", follow_redirects=False)
        login = client.post(
            "/login",
            data={"email": email, "password": "test-password-123", "role": "artist"},
            follow_redirects=False,
        )
        try:
            self.assertEqual(login.status_code, 303)
            self.assertEqual(login.headers["location"], "/artist")
            self.assertTrue(client.cookies.get(ACCOUNT_SESSION_COOKIE))
            self.assertIn("httponly", login.headers["set-cookie"].lower())
            self.assertEqual(client.get("/artist").status_code, 200)
            switch = client.post("/role", data={"role": "reader"}, follow_redirects=False)
            self.assertEqual(switch.headers["location"], "/reader")
            self.assertEqual(client.get("/reader").status_code, 200)
        finally:
            client.close()

    def test_reader_books_have_individual_playlists_and_ratings(self):
        reader = _new_account("reader")
        playlist_one = "37i9dQZF1DXcBWIGoYBM5M"
        playlist_two = "37i9dQZF1DX4JAvHpjipBk"
        try:
            shelf_page = reader.get("/reader")
            self.assertEqual(shelf_page.status_code, 200)
            self.assertIn('href="/books/b1"', shelf_page.text)
            self.assertIn("wood-rack", shelf_page.text)

            detail = reader.get("/books/b1")
            self.assertEqual(detail.status_code, 200)
            self.assertIn('name="rating"', detail.text)
            self.assertIn('name="review"', detail.text)

            saved_review = reader.post(
                "/books/b1/review",
                data={"rating": "5", "review": "A wonderful story."},
                follow_redirects=False,
            )
            self.assertEqual(saved_review.status_code, 303)
            reader.post(
                "/books/b1/soundtrack",
                data={
                    "mood_label": "Harbor at night",
                    "external_url": f"https://open.spotify.com/playlist/{playlist_one}",
                },
                follow_redirects=False,
            )
            reader.post(
                "/books/b2/soundtrack",
                data={
                    "mood_label": "Moonbrook tea",
                    "external_url": f"https://open.spotify.com/playlist/{playlist_two}",
                },
                follow_redirects=False,
            )

            book_one = reader.get("/books/b1")
            book_two = reader.get("/books/b2")
            self.assertIn(f"/embed/playlist/{playlist_one}", book_one.text)
            self.assertIn("A wonderful story.", book_one.text)
            self.assertIn(f"/embed/playlist/{playlist_two}", book_two.text)
            self.assertNotIn(playlist_one, book_two.text)
        finally:
            reader.close()

    def test_reader_can_restore_bookshelf_actions(self):
        reader = _new_account("reader")
        try:
            added = reader.post(
                "/books",
                data={"title": "A New Realm", "author": "R. Reader", "cover_artist": ""},
                follow_redirects=False,
            )
            self.assertEqual(added.status_code, 303)
            session = get_session(reader.cookies.get(ACCOUNT_SESSION_COOKIE))
            store = load_store(session.workspace_id)
            book_ids = store[2].keys()
            self.assertEqual(len(store[2]), 3)

            order = ["b2", "b1", next(book_id for book_id in book_ids if book_id not in {"b1", "b2"})]
            reordered = reader.post(
                "/shelf/reorder",
                json={"order": order, "moved_book_id": "b2", "status": "reading"},
            )
            self.assertEqual(reordered.status_code, 200)
            reader.post("/shelf/b2/reread", follow_redirects=False)
            reader.post("/shelf/b2/recommend", follow_redirects=False)

            store = load_store(session.workspace_id)
            self.assertEqual(store[3], order)
            self.assertEqual(store[5]["b2"].status.value, "reading")
            self.assertEqual(store[5]["b2"].reread_count, 1)
            self.assertTrue(store[5]["b2"].recommended)
        finally:
            reader.close()


if __name__ == "__main__":
    unittest.main()
