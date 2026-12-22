import re
from urllib.parse import urlparse

PLAYLIST_ID_RE = re.compile(r"^[A-Za-z0-9]{22}$")


def extract_spotify_playlist_id(url: str) -> str | None:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"https", "http"}:
        return None
    if parsed.netloc not in {"open.spotify.com", "www.open.spotify.com"}:
        return None

    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) >= 2 and parts[0] == "playlist":
        playlist_id = parts[1]
        if PLAYLIST_ID_RE.match(playlist_id):
            return playlist_id
    return None


def spotify_embed_url(url: str) -> str | None:
    playlist_id = extract_spotify_playlist_id(url)
    if not playlist_id:
        return None
    return f"https://open.spotify.com/embed/playlist/{playlist_id}"