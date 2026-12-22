from enum import Enum
from pydantic import BaseModel, HttpUrl


class RoleMode(str, Enum):
    READER = "reader"
    AUTHOR = "author"
    ARTIST = "artist"


class ShelfStatus(str, Enum):
    TBR = "tbr"
    READING = "reading"
    READ = "read"


class ThemeMode(str, Enum):
    DARK_FANTASY = "dark-fantasy"
    PASTEL_WHIMSY = "pastel-whimsy"
    PRESSROOM = "pressroom"


class Book(BaseModel):
    id: str
    title: str
    author: str
    cover_artist: str | None = None
    genre: str = "Speculative"
    synopsis: str = ""
    spine_color: str = "#5c3d2e"
    height_px: int = 188


class Soundtrack(BaseModel):
    id: str
    book_id: str
    mood_label: str
    external_url: HttpUrl
    spotify_playlist_id: str | None = None
    is_primary: bool = True


class Snippet(BaseModel):
    id: str
    book_id: str
    excerpt: str
    mood_tag: str = "atmosphere"


class ShelfItem(BaseModel):
    book_id: str
    status: ShelfStatus = ShelfStatus.TBR
    position: int = 0
    reread_count: int = 0
    recommended: bool = False
    recommendation_note: str = ""
    rating: int | None = None
    review: str = ""


class ChapterDraft(BaseModel):
    id: str
    book_id: str = "b1"
    title: str
    body: str = ""
    font_key: str = "garamond"


class CoverPitch(BaseModel):
    id: str
    book_id: str = "b1"
    artist_name: str
    palette_notes: str
    image_url: str = ""
    status: str = "Concept"


class MapSpec(BaseModel):
    seed: int = 409
    style: str = "fantasy"
    region_name: str = "The Glass Reach"
    landmarks: list[str] = []


class StickyNote(BaseModel):
    id: str
    text: str
    color: str = "amber"