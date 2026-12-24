import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Generator
from uuid import uuid4

from app import cloud

DATABASE_PATH = Path(os.environ.get("INKREALM_COMMUNITY_DB", "data/community.sqlite3"))
PASSWORD_ITERATIONS = 600_000
SESSION_LIFETIME_SECONDS = 30 * 24 * 60 * 60
ROLE_LABELS = {"author": "Author", "reader": "Reader", "artist": "Cover Artist"}
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PASSWORD_DUMMY_SALT = b"inkrealm-login-timing"
PASSWORD_DUMMY_HASH = hashlib.pbkdf2_hmac(
    "sha256",
    b"not-a-user-password",
    PASSWORD_DUMMY_SALT,
    PASSWORD_ITERATIONS,
)


class AccountAlreadyExistsError(ValueError):
    pass


class CommunityPermissionError(PermissionError):
    pass


class UpdateNotFoundError(LookupError):
    pass


@dataclass(frozen=True)
class AccountSession:
    user_id: str
    email: str
    display_name: str
    role: str
    workspace_id: str


@contextmanager
def _connection() -> Generator[sqlite3.Connection, None, None]:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_community_store() -> None:
    if cloud.is_enabled():
        return
    with _connection() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                display_name TEXT NOT NULL,
                password_salt TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                role TEXT NOT NULL CHECK (role IN ('author', 'reader', 'artist')),
                expires_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS sessions_expiry_idx ON sessions(expires_at);
            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS updates (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                author_role TEXT NOT NULL CHECK (author_role IN ('author', 'reader', 'artist')),
                title TEXT NOT NULL DEFAULT '',
                body TEXT NOT NULL,
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS updates_created_idx ON updates(created_at DESC);
            CREATE TABLE IF NOT EXISTS comments (
                id TEXT PRIMARY KEY,
                update_id TEXT NOT NULL REFERENCES updates(id) ON DELETE CASCADE,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                role TEXT NOT NULL CHECK (role IN ('author', 'reader', 'artist')),
                body TEXT NOT NULL,
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS comments_update_idx ON comments(update_id, created_at);
            """
        )


def _derive_password(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS)


def validate_registration(email: str, display_name: str, password: str) -> tuple[str, str]:
    normalized_email = email.strip().casefold()
    normalized_name = display_name.strip()
    if not EMAIL_PATTERN.fullmatch(normalized_email) or len(normalized_email) > 254:
        raise ValueError("Enter a valid email address.")
    if not normalized_name or len(normalized_name) > 60:
        raise ValueError("Display name must be between 1 and 60 characters.")
    if len(password) < 8 or len(password) > 256:
        raise ValueError("Password must be between 8 and 256 characters.")
    return normalized_email, normalized_name


def register_account(email: str, display_name: str, password: str) -> str:
    normalized_email, normalized_name = validate_registration(email, display_name, password)
    user_id = uuid4().hex
    salt = secrets.token_bytes(16)
    password_hash = _derive_password(password, salt)
    try:
        with _connection() as connection:
            connection.execute(
                """
                INSERT INTO users (id, email, display_name, password_salt, password_hash, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    normalized_email,
                    normalized_name,
                    salt.hex(),
                    password_hash.hex(),
                    time.time(),
                ),
            )
            connection.execute(
                "INSERT OR IGNORE INTO app_settings (key, value) VALUES ('legacy_workspace_owner', ?)",
                (user_id,),
            )
    except sqlite3.IntegrityError as error:
        raise AccountAlreadyExistsError("An account with that email already exists.") from error
    return user_id


def authenticate_account(email: str, password: str) -> str | None:
    normalized_email = email.strip().casefold()
    with _connection() as connection:
        user = connection.execute(
            "SELECT id, password_salt, password_hash FROM users WHERE email = ?",
            (normalized_email,),
        ).fetchone()
    if len(password) > 256:
        return None

    if user is None:
        salt = PASSWORD_DUMMY_SALT
        expected_hash = PASSWORD_DUMMY_HASH
    else:
        salt = bytes.fromhex(user["password_salt"])
        expected_hash = bytes.fromhex(user["password_hash"])
    actual_hash = _derive_password(password, salt)
    if user is None or not hmac.compare_digest(actual_hash, expected_hash):
        return None
    return user["id"]


def create_session(user_id: str, role: str) -> str:
    if role not in ROLE_LABELS:
        raise ValueError("Choose a valid workspace.")
    session_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(session_token.encode("ascii")).hexdigest()
    with _connection() as connection:
        user = connection.execute("SELECT id FROM users WHERE id = ?", (user_id,)).fetchone()
        if user is None:
            raise LookupError("Account no longer exists.")
        connection.execute(
            "INSERT INTO sessions (token_hash, user_id, role, expires_at) VALUES (?, ?, ?, ?)",
            (token_hash, user_id, role, time.time() + SESSION_LIFETIME_SECONDS),
        )
    return session_token


def get_session(session_token: str | None) -> AccountSession | None:
    if not session_token:
        return None
    token_hash = hashlib.sha256(session_token.encode("utf-8")).hexdigest()
    now = time.time()
    with _connection() as connection:
        connection.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        row = connection.execute(
            """
            SELECT s.user_id, s.role, u.email, u.display_name, setting.value AS legacy_owner
            FROM sessions AS s
            JOIN users AS u ON u.id = s.user_id
            LEFT JOIN app_settings AS setting ON setting.key = 'legacy_workspace_owner'
            WHERE s.token_hash = ? AND s.expires_at > ?
            """,
            (token_hash, now),
        ).fetchone()
    if row is None:
        return None
    workspace_id = "legacy" if row["user_id"] == row["legacy_owner"] else row["user_id"]
    return AccountSession(
        user_id=row["user_id"],
        email=row["email"],
        display_name=row["display_name"],
        role=row["role"],
        workspace_id=workspace_id,
    )


def set_session_role(session_token: str, role: str) -> bool:
    if role not in ROLE_LABELS:
        raise ValueError("Choose a valid workspace.")
    token_hash = hashlib.sha256(session_token.encode("utf-8")).hexdigest()
    with _connection() as connection:
        result = connection.execute(
            "UPDATE sessions SET role = ? WHERE token_hash = ? AND expires_at > ?",
            (role, token_hash, time.time()),
        )
    return result.rowcount == 1


def end_session(session_token: str | None) -> None:
    if not session_token:
        return
    token_hash = hashlib.sha256(session_token.encode("utf-8")).hexdigest()
    with _connection() as connection:
        connection.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))


def can_comment(post_role: str, commenter_role: str) -> bool:
    if post_role == "author":
        return commenter_role in {"reader", "artist"}
    return post_role in {"reader", "artist"} and commenter_role == "author"


def create_update(
    user_id: str,
    role: str,
    title: str,
    body: str,
    display_name: str = "Inkrealm member",
) -> None:
    normalized_title = title.strip()
    normalized_body = body.strip()
    if role not in ROLE_LABELS:
        raise ValueError("Choose a valid workspace.")
    if len(normalized_title) > 100:
        raise ValueError("Update titles cannot exceed 100 characters.")
    if not normalized_body or len(normalized_body) > 5000:
        raise ValueError("Update text must be between 1 and 5,000 characters.")
    if cloud.is_enabled():
        cloud.insert_update(user_id, role, display_name, normalized_title, normalized_body)
        return
    with _connection() as connection:
        connection.execute(
            """
            INSERT INTO updates (id, user_id, author_role, title, body, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (uuid4().hex, user_id, role, normalized_title, normalized_body, time.time()),
        )


def list_updates(current_role: str, limit: int = 50) -> list[dict]:
    if cloud.is_enabled():
        updates = cloud.list_updates(limit)
        return [
            {
                "id": update["id"],
                "user_id": update["user_id"],
                "display_name": update["display_name"],
                "role": update["author_role"],
                "role_label": ROLE_LABELS[update["author_role"]],
                "title": update["title"],
                "body": update["body"],
                "created_at": _format_time(update["created_at"]),
                "comments": [
                    {
                        "display_name": comment["display_name"],
                        "role": comment["role"],
                        "role_label": ROLE_LABELS[comment["role"]],
                        "body": comment["body"],
                        "created_at": _format_time(comment["created_at"]),
                    }
                    for comment in update["comments"]
                ],
                "can_comment": can_comment(update["author_role"], current_role),
            }
            for update in updates
        ]
    with _connection() as connection:
        updates = connection.execute(
            """
            SELECT p.id, p.user_id, p.author_role, p.title, p.body, p.created_at, u.display_name
            FROM updates AS p
            JOIN users AS u ON u.id = p.user_id
            ORDER BY p.created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        if not updates:
            return []
        placeholders = ",".join("?" for _ in updates)
        comments = connection.execute(
            f"""
            SELECT c.id, c.update_id, c.role, c.body, c.created_at, u.display_name
            FROM comments AS c
            JOIN users AS u ON u.id = c.user_id
            WHERE c.update_id IN ({placeholders})
            ORDER BY c.created_at
            """,
            tuple(update["id"] for update in updates),
        ).fetchall()

    comments_by_update: dict[str, list[dict]] = {update["id"]: [] for update in updates}
    for comment in comments:
        comments_by_update[comment["update_id"]].append(
            {
                "display_name": comment["display_name"],
                "role": comment["role"],
                "role_label": ROLE_LABELS[comment["role"]],
                "body": comment["body"],
                "created_at": _format_time(comment["created_at"]),
            }
        )
    return [
        {
            "id": update["id"],
            "user_id": update["user_id"],
            "display_name": update["display_name"],
            "role": update["author_role"],
            "role_label": ROLE_LABELS[update["author_role"]],
            "title": update["title"],
            "body": update["body"],
            "created_at": _format_time(update["created_at"]),
            "comments": comments_by_update[update["id"]],
            "can_comment": can_comment(update["author_role"], current_role),
        }
        for update in updates
    ]


def add_comment(
    update_id: str,
    user_id: str,
    role: str,
    body: str,
    display_name: str = "Inkrealm member",
) -> None:
    normalized_body = body.strip()
    if role not in ROLE_LABELS:
        raise ValueError("Choose a valid workspace.")
    if not normalized_body or len(normalized_body) > 2000:
        raise ValueError("Replies must be between 1 and 2,000 characters.")
    if cloud.is_enabled():
        post_role = cloud.get_update_role(update_id)
        if post_role is None:
            raise UpdateNotFoundError("Update not found.")
        if not can_comment(post_role, role):
            raise CommunityPermissionError("Your selected workspace cannot reply to this update.")
        cloud.insert_comment(update_id, user_id, role, display_name, normalized_body)
        return
    with _connection() as connection:
        post = connection.execute(
            "SELECT author_role FROM updates WHERE id = ?",
            (update_id,),
        ).fetchone()
        if post is None:
            raise UpdateNotFoundError("Update not found.")
        if not can_comment(post["author_role"], role):
            raise CommunityPermissionError("Your selected workspace cannot reply to this update.")
        connection.execute(
            """
            INSERT INTO comments (id, update_id, user_id, role, body, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (uuid4().hex, update_id, user_id, role, normalized_body, time.time()),
        )


def _format_time(timestamp: float | str) -> str:
    if isinstance(timestamp, str):
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone().strftime("%b %d, %Y - %I:%M %p")
    return datetime.fromtimestamp(timestamp, timezone.utc).astimezone().strftime("%b %d, %Y - %I:%M %p")
