import json
import os
import re
from datetime import date, timedelta
from pathlib import Path
from uuid import UUID

from app import cloud
from app.models import (
    Book,
    ChapterDraft,
    CoverPitch,
    MapPlace,
    MapSpec,
    RoleMode,
    ShelfItem,
    ShelfStatus,
    Snippet,
    Soundtrack,
    StickyNote,
    ThemeMode,
)

STORE_PATH = Path(os.environ.get("INKREALM_STORE_PATH", "data/store.json"))
USER_STORE_DIR = Path(os.environ.get("INKREALM_USER_STORE_DIR", "data/user_stores"))


def _valid_cloud_workspace_id(workspace_id: str) -> bool:
    try:
        UUID(workspace_id)
    except ValueError:
        return False
    return True


def _store_path(workspace_id: str | None) -> Path:
    if workspace_id is None or workspace_id == "legacy":
        return STORE_PATH
    if not re.fullmatch(r"[0-9a-f]{32}", workspace_id):
        raise ValueError("Invalid workspace identifier.")
    return USER_STORE_DIR / f"{workspace_id}.json"


def _default_data() -> dict:
    today = date.today()
    sample_streak = [(today - timedelta(days=i)).isoformat() for i in (0, 1, 2, 4, 5)]
    return {
        "theme": ThemeMode.PRESSROOM.value,
        "active_role": RoleMode.AUTHOR.value,
        "books": {
            "b1": {
                "id": "b1",
                "title": "The Glass Harbor",
                "author": "Maren Solis",
                "cover_artist": "Devon Park",
                "genre": "Fantasy",
                "synopsis": "Lantern-keepers trade memories along a fogbound coast.",
                "spine_color": "#2f4858",
                "height_px": 196,
            },
            "b2": {
                "id": "b2",
                "title": "Tea at Moonbrook",
                "author": "Fern Tealeaf",
                "cover_artist": "Sora Lin",
                "genre": "Cozy Fantasy",
                "synopsis": "A kettle that brews tomorrow's weather.",
                "spine_color": "#7d5a7a",
                "height_px": 176,
            },
        },
        "shelf_order": ["b1", "b2"],
        "snippets": [
            {
                "id": "s1",
                "book_id": "b1",
                "excerpt": "Every tide brought back a name the harbor had sworn to forget.",
                "mood_tag": "rainy-coast",
            }
        ],
        "shelf": {
            "b1": {"book_id": "b1", "status": ShelfStatus.READING.value, "position": 0, "reread_count": 1, "recommended": True, "recommendation_note": "Great atmosphere."},
            "b2": {"book_id": "b2", "status": ShelfStatus.TBR.value, "position": 1, "reread_count": 0, "recommended": False, "recommendation_note": ""},
        },
        "chapters": [
            {
                "id": "c1",
                "book_id": "b1",
                "title": "Chapter 1: Low Tide",
                "body": "The brass lamps along the jetty flickered whenever a skiff entered the fog.",
                "font_key": "garamond",
                "is_completed": True,
            },
            {
                "id": "c2",
                "book_id": "b1",
                "title": "Chapter 2: Salt & Brass",
                "body": "By dusk, the harbor bell had rung three times for no ship at all.",
                "font_key": "garamond",
                "is_completed": False,
            },
        ],
        "covers": [
            {
                "id": "cv1",
                "book_id": "b1",
                "artist_name": "Devon Park",
                "palette_notes": "Sea-slate, tarnished brass, warm lantern glow",
                "image_url": "",
                "status": "Final Proof",
            }
        ],
        "map_spec": {
            "seed": 409,
            "style": "fantasy",
            "region_name": "The Glass Reach",
            "places": [
                {"name": "Lantern Quay", "x": 28.0, "y": 54.0},
                {"name": "Cinder Spire", "x": 58.0, "y": 34.0},
                {"name": "Fog Fen", "x": 45.0, "y": 72.0},
            ],
        },
        "sticky_notes": [
            {"id": "n1", "text": "Opening line idea: a lighthouse that only beams backward.", "color": "amber"},
            {"id": "n2", "text": "Check whether Moonbrook is east or west of the ridge.", "color": "sage"},
        ],
        "writing_streak_days": sample_streak,
        "soundtracks": {},
    }


def load_store(workspace_id: str | None = None):
    if cloud.is_enabled() and workspace_id not in (None, "legacy"):
        if not _valid_cloud_workspace_id(workspace_id):
            raise ValueError("Invalid workspace identifier.")
        raw = cloud.load_workspace(workspace_id)
        if raw is None:
            raw = _default_data()
            cloud.save_workspace(workspace_id, raw)
    else:
        store_path = _store_path(workspace_id)
        if not store_path.exists():
            store_path.parent.mkdir(parents=True, exist_ok=True)
            raw = _default_data()
            store_path.write_text(json.dumps(raw, indent=2), encoding="utf-8")
        else:
            raw = json.loads(store_path.read_text(encoding="utf-8"))

    try:
        theme = ThemeMode(raw.get("theme", ThemeMode.PRESSROOM.value))
    except ValueError:
        theme = ThemeMode.PRESSROOM

    try:
        active_role = RoleMode(raw.get("active_role", RoleMode.AUTHOR.value))
    except ValueError:
        active_role = RoleMode.AUTHOR

    books = {k: Book.model_validate(v) for k, v in raw.get("books", {}).items()}
    shelf_order = [bid for bid in raw.get("shelf_order", list(books.keys())) if bid in books]
    for bid in books:
        if bid not in shelf_order:
            shelf_order.append(bid)

    snippets = [Snippet.model_validate(s) for s in raw.get("snippets", [])]
    shelf = {k: ShelfItem.model_validate(v) for k, v in raw.get("shelf", {}).items()}
    chapters = [ChapterDraft.model_validate(c) for c in raw.get("chapters", [])]
    covers = [CoverPitch.model_validate(c) for c in raw.get("covers", [])]

    raw_map = raw.get("map_spec", {})
    if "places" not in raw_map and "landmarks" in raw_map:
        raw_map["places"] = [
            {"name": name, "x": 25.0 + (i * 15.0) % 55.0, "y": 30.0 + (i * 19.0) % 45.0}
            for i, name in enumerate(raw_map["landmarks"][:16])
        ]
    map_spec = MapSpec.model_validate(raw_map)

    sticky_notes = [StickyNote.model_validate(n) for n in raw.get("sticky_notes", [])]
    writing_streak_days = sorted(set(raw.get("writing_streak_days", [])))
    soundtracks = {k: Soundtrack.model_validate(v) for k, v in raw.get("soundtracks", {}).items()}
    return (
        theme,
        active_role,
        books,
        shelf_order,
        snippets,
        shelf,
        chapters,
        covers,
        map_spec,
        sticky_notes,
        writing_streak_days,
        soundtracks,
    )


def save_store(
    theme: ThemeMode,
    active_role: RoleMode,
    books: dict[str, Book],
    shelf_order: list[str],
    snippets: list[Snippet],
    shelf: dict[str, ShelfItem],
    chapters: list[ChapterDraft],
    covers: list[CoverPitch],
    map_spec: MapSpec,
    sticky_notes: list[StickyNote],
    writing_streak_days: list[str],
    soundtracks: dict[str, Soundtrack],
    *,
    workspace_id: str | None = None,
) -> None:
    payload = {
        "theme": theme.value,
        "active_role": active_role.value,
        "books": {k: v.model_dump(mode="json") for k, v in books.items()},
        "shelf_order": shelf_order,
        "snippets": [s.model_dump(mode="json") for s in snippets],
        "shelf": {k: v.model_dump(mode="json") for k, v in shelf.items()},
        "chapters": [c.model_dump(mode="json") for c in chapters],
        "covers": [c.model_dump(mode="json") for c in covers],
        "map_spec": map_spec.model_dump(mode="json"),
        "sticky_notes": [n.model_dump(mode="json") for n in sticky_notes],
        "writing_streak_days": sorted(set(writing_streak_days)),
        "soundtracks": {k: v.model_dump(mode="json") for k, v in soundtracks.items()},
    }
    if cloud.is_enabled() and workspace_id not in (None, "legacy"):
        if not _valid_cloud_workspace_id(workspace_id):
            raise ValueError("Invalid workspace identifier.")
        cloud.save_workspace(workspace_id, payload)
        return
    store_path = _store_path(workspace_id)
    store_path.parent.mkdir(parents=True, exist_ok=True)
    store_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")