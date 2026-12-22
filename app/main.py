import random
from uuid import uuid4

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.generators import generate_names
from app.models import (
    Book,
    ChapterDraft,
    CoverPitch,
    MapSpec,
    RoleMode,
    ShelfItem,
    ShelfStatus,
    Soundtrack,
    StickyNote,
    ThemeMode,
)
from app.spotify import spotify_embed_url
from app.storage import load_store, save_store

app = FastAPI(title="Inkrealm")
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

THEMES = [
    ("pressroom", "Pressroom Editorial"),
    ("dark-fantasy", "Dark Fantasy"),
    ("pastel-whimsy", "Mystical Pastel Whimsy"),
]

FONT_OPTIONS = [
    ("garamond", "Literary Serif (Garamond / Georgia)"),
    ("press", "Classic Press (Palatino / Book Antiqua)"),
    ("clean", "Modern Sans (Segoe UI / System)"),
    ("draft", "Typewriter Draft (Consolas / Courier)"),
]

SPINE_COLORS = ["#2f4858", "#7d5a7a", "#6e2c25", "#3b5b49", "#8c5a2b", "#46496e"]


def _redirect_target(request: Request, fallback: str = "/reader") -> str:
    referer = request.headers.get("referer", "")
    for path in ("/reader", "/author", "/artist", "/login"):
        if path in referer:
            return path
    return fallback


def _base_context(request: Request, theme, active_role, sticky_notes, page_key: str):
    return {
        "request": request,
        "theme": theme.value,
        "themes": THEMES,
        "active_role": active_role.value,
        "sticky_notes": sticky_notes,
        "page_key": page_key,
    }


def _role_route(role: RoleMode) -> str:
    return {
        RoleMode.READER: "/reader",
        RoleMode.AUTHOR: "/author",
        RoleMode.ARTIST: "/artist",
    }[role]


@app.get("/", response_class=HTMLResponse)
def root_redirect():
    _, active_role, *_ = load_store()
    return RedirectResponse(url=_role_route(active_role), status_code=303)


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    theme, active_role, *_, sticky_notes, _ = load_store()
    ctx = _base_context(request, theme, active_role, sticky_notes, "login")
    return templates.TemplateResponse(request=request, name="login.html", context=ctx)


@app.post("/role")
def set_role(role: RoleMode = Form(...)):
    theme, _, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks = load_store()
    save_store(theme, role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks)
    return RedirectResponse(url=_role_route(role), status_code=303)


@app.post("/theme")
def set_theme(request: Request, theme: ThemeMode = Form(...)):
    _, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks = load_store()
    save_store(theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks)
    return RedirectResponse(url=_redirect_target(request), status_code=303)


@app.get("/reader", response_class=HTMLResponse)
def reader_page(request: Request):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks = load_store()

    def entries_for(status: ShelfStatus):
        out = []
        for idx, bid in enumerate(shelf_order):
            book = books.get(bid)
            item = shelf.get(bid)
            if book and item and item.status == status:
                item.position = idx
                out.append({"item": item, "book": book})
        return out

    recommended_entries = [
        {"item": shelf[bid], "book": books[bid]}
        for bid in shelf_order
        if bid in books and bid in shelf and shelf[bid].recommended
    ]

    primary_soundtrack = next((s for s in soundtracks.values() if s.is_primary), None)
    embed_url = spotify_embed_url(str(primary_soundtrack.external_url)) if primary_soundtrack else None

    ctx = _base_context(request, theme, active_role, sticky_notes, "reader")
    ctx.update(
        {
            "tbr_books": entries_for(ShelfStatus.TBR),
            "reading_books": entries_for(ShelfStatus.READING),
            "read_books": entries_for(ShelfStatus.READ),
            "recommended_entries": recommended_entries,
            "soundtrack": primary_soundtrack,
            "embed_url": embed_url,
        }
    )
    return templates.TemplateResponse(request=request, name="reader.html", context=ctx)


@app.post("/books")
def add_book(
    title: str = Form(...),
    author: str = Form(...),
    cover_artist: str = Form(""),
    genre: str = Form("Speculative"),
    synopsis: str = Form(""),
):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks = load_store()
    book_id = f"b-{uuid4().hex[:6]}"
    books[book_id] = Book(
        id=book_id,
        title=title.strip(),
        author=author.strip(),
        cover_artist=cover_artist.strip() or None,
        genre=genre.strip() or "Speculative",
        synopsis=synopsis.strip(),
        spine_color=SPINE_COLORS[len(books) % len(SPINE_COLORS)],
        height_px=174 + ((len(books) * 11) % 36),
    )
    shelf[book_id] = ShelfItem(book_id=book_id, status=ShelfStatus.TBR, position=len(shelf_order))
    shelf_order.append(book_id)
    save_store(theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks)
    return RedirectResponse(url="/reader", status_code=303)


@app.post("/shelf/{book_id}/status")
def update_shelf_status(book_id: str, status: ShelfStatus = Form(...)):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks = load_store()
    if book_id in shelf:
        shelf[book_id].status = status
        save_store(theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks)
    return RedirectResponse(url="/reader", status_code=303)


@app.post("/shelf/{book_id}/reread")
def reread_book(book_id: str):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks = load_store()
    if book_id in shelf:
        shelf[book_id].reread_count += 1
        shelf[book_id].status = ShelfStatus.READING
        save_store(theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks)
    return RedirectResponse(url="/reader", status_code=303)


@app.post("/shelf/{book_id}/recommend")
def recommend_book(book_id: str, note: str = Form("")):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks = load_store()
    if book_id in shelf:
        item = shelf[book_id]
        item.recommended = not item.recommended if not note.strip() else True
        if note.strip():
            item.recommendation_note = note.strip()
        save_store(theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks)
    return RedirectResponse(url="/reader", status_code=303)


@app.post("/shelf/reorder")
async def reorder_shelf(request: Request):
    data = await request.json()
    ordered_ids = data.get("order", [])
    target_status_raw = data.get("status")
    moved_book_id = data.get("moved_book_id")

    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks = load_store()
    if moved_book_id in shelf and target_status_raw:
        try:
            shelf[moved_book_id].status = ShelfStatus(target_status_raw)
        except ValueError:
            pass

    seen = [bid for bid in ordered_ids if bid in books and bid not in seen_init()] if False else []
    for bid in ordered_ids:
        if bid in books and bid not in seen:
            seen.append(bid)
    for bid in shelf_order:
        if bid not in seen:
            seen.append(bid)
    for idx, bid in enumerate(seen):
        if bid in shelf:
            shelf[bid].position = idx

    save_store(theme, active_role, books, seen, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks)
    return JSONResponse({"ok": True, "order": seen})


@app.get("/author", response_class=HTMLResponse)
def author_page(
    request: Request,
    chapter_id: str | None = None,
    gen_kind: str = "character",
    gen_vibe: str = "fantasy",
    gen_count: int = 0,
):
    theme, active_role, books, _, _, _, chapters, _, map_spec, sticky_notes, soundtracks = load_store()
    active_chapter = next((c for c in chapters if c.id == chapter_id), None) or (chapters[0] if chapters else None)
    primary_soundtrack = next((s for s in soundtracks.values() if s.is_primary), None)
    embed_url = spotify_embed_url(str(primary_soundtrack.external_url)) if primary_soundtrack else None
    generated_names = generate_names(kind=gen_kind, vibe=gen_vibe, count=gen_count) if gen_count > 0 else []

    ctx = _base_context(request, theme, active_role, sticky_notes, "author")
    ctx.update(
        {
            "books": list(books.values()),
            "chapters": chapters,
            "active_chapter": active_chapter,
            "font_options": FONT_OPTIONS,
            "generated_names": generated_names,
            "gen_kind": gen_kind,
            "gen_vibe": gen_vibe,
            "map_spec": map_spec,
            "soundtrack": primary_soundtrack,
            "embed_url": embed_url,
        }
    )
    return templates.TemplateResponse(request=request, name="author.html", context=ctx)


@app.post("/chapters/save")
def save_chapter(
    chapter_id: str = Form(""),
    book_id: str = Form("b1"),
    title: str = Form(...),
    body: str = Form(""),
    font_key: str = Form("garamond"),
):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks = load_store()
    valid_fonts = {k for k, _ in FONT_OPTIONS}
    chosen_font = font_key if font_key in valid_fonts else "garamond"

    if chapter_id:
        for ch in chapters:
            if ch.id == chapter_id:
                ch.book_id = book_id if book_id in books else ch.book_id
                ch.title = title.strip() or ch.title
                ch.body = body
                ch.font_key = chosen_font
                break
        saved_id = chapter_id
    else:
        saved_id = f"c-{uuid4().hex[:6]}"
        chapters.append(
            ChapterDraft(
                id=saved_id,
                book_id=book_id if book_id in books else "b1",
                title=title.strip() or "Untitled Chapter",
                body=body,
                font_key=chosen_font,
            )
        )

    save_store(theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks)
    return RedirectResponse(url=f"/author?chapter_id={saved_id}", status_code=303)


@app.post("/generators")
def run_generator(kind: str = Form("character"), vibe: str = Form("fantasy"), count: int = Form(5)):
    return RedirectResponse(url=f"/author?gen_kind={kind}&gen_vibe={vibe}&gen_count={count}", status_code=303)


@app.post("/map/generate")
def generate_map(
    region_name: str = Form("The Glass Reach"),
    style: str = Form("fantasy"),
    seed: int = Form(0),
):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, _, sticky_notes, soundtracks = load_store()
    chosen_seed = seed if seed > 0 else random.randint(100, 9999)
    landmarks = generate_names(kind="place", vibe=style, count=4)
    map_spec = MapSpec(
        seed=chosen_seed,
        style=style if style in {"fantasy", "whimsy", "pressroom"} else "fantasy",
        region_name=region_name.strip() or "Unnamed Realm",
        landmarks=landmarks,
    )
    save_store(theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks)
    return RedirectResponse(url="/author#map-visualizer", status_code=303)


@app.get("/artist", response_class=HTMLResponse)
def artist_page(request: Request):
    theme, active_role, books, *_, covers, _, sticky_notes, _ = load_store()
    ctx = _base_context(request, theme, active_role, sticky_notes, "artist")
    ctx.update({"books": list(books.values()), "covers": covers})
    return templates.TemplateResponse(request=request, name="artist.html", context=ctx)


@app.post("/covers")
def add_cover(
    book_id: str = Form("b1"),
    artist_name: str = Form(...),
    palette_notes: str = Form(...),
    image_url: str = Form(""),
    status: str = Form("Concept"),
):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks = load_store()
    covers.insert(
        0,
        CoverPitch(
            id=f"cv-{uuid4().hex[:6]}",
            book_id=book_id if book_id in books else "b1",
            artist_name=artist_name.strip() or "Studio Artist",
            palette_notes=palette_notes.strip(),
            image_url=image_url.strip(),
            status=status.strip() or "Concept",
        ),
    )
    if book_id in books and artist_name.strip():
        books[book_id].cover_artist = artist_name.strip()
    save_store(theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks)
    return RedirectResponse(url="/artist", status_code=303)


@app.post("/notes")
def add_sticky_note(request: Request, text: str = Form(...), color: str = Form("amber")):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks = load_store()
    if text.strip():
        sticky_notes.insert(
            0,
            StickyNote(
                id=f"n-{uuid4().hex[:6]}",
                text=text.strip(),
                color=color if color in {"amber", "sage", "rose"} else "amber",
            ),
        )
        save_store(theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks)
    return RedirectResponse(url=_redirect_target(request), status_code=303)


@app.post("/notes/{note_id}/delete")
def delete_sticky_note(request: Request, note_id: str):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks = load_store()
    sticky_notes = [n for n in sticky_notes if n.id != note_id]
    save_store(theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks)
    return RedirectResponse(url=_redirect_target(request), status_code=303)


@app.post("/soundtrack")
def set_soundtrack(request: Request, book_id: str = Form("b1"), mood_label: str = Form("Late-night draft"), external_url: str = Form(...)):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks = load_store()
    embed_url = spotify_embed_url(external_url)
    if embed_url:
        playlist_id = embed_url.rsplit("/", 1)[-1]
        for existing in soundtracks.values():
            existing.is_primary = False
        soundtracks["st1"] = Soundtrack(
            id="st1",
            book_id=book_id,
            mood_label=mood_label.strip() or "Soundtrack",
            external_url=external_url.strip(),
            spotify_playlist_id=playlist_id,
            is_primary=True,
        )
        save_store(theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, soundtracks)
    return RedirectResponse(url=_redirect_target(request), status_code=303)