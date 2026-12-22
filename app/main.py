import calendar
import random
from datetime import date
from uuid import uuid4

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.generators import generate_character_names, generate_place_names
from app.models import (
    Book,
    ChapterDraft,
    CoverPitch,
    MapPlace,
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
    ("midnight-ink", "Midnight Ink"),
    ("botanical-study", "Botanical Study"),
    ("candlelit-library", "Candlelit Library"),
    ("frosted-astral", "Frosted Astral"),
    ("desert-parchment", "Desert Parchment"),
    ("gothic-velvet", "Gothic Velvet"),
    ("cozy-matcha", "Cozy Matcha"),
]

FONT_OPTIONS = [
    ("garamond", "EB Garamond (Literary Serif)"),
    ("lora", "Lora (Warm Editorial)"),
    ("merriweather", "Merriweather (Classic Book)"),
    ("playfair", "Playfair Display (Storybook)"),
    ("cormorant", "Cormorant Garamond (High Fantasy)"),
    ("crimson", "Crimson Pro (Press Serif)"),
    ("libre-baskerville", "Libre Baskerville (Novel Print)"),
    ("spectral", "Spectral (Screen Serif)"),
    ("bitter", "Bitter (Slab Print)"),
    ("literata", "Literata (E-Reader Serif)"),
    ("inter", "Inter (Clean Modern)"),
    ("dm-sans", "DM Sans (Airy Sans)"),
    ("nunito", "Nunito (Soft Whimsy)"),
    ("work-sans", "Work Sans (Studio Sans)"),
    ("source-sans", "Source Sans 3 (Crisp Draft)"),
    ("courier-prime", "Courier Prime (Typewriter)"),
    ("space-mono", "Space Mono (Editorial Mono)"),
    ("jetbrains-mono", "JetBrains Mono (Structured Draft)"),
    ("caveat", "Caveat (Handwritten Margin)"),
    ("cinzel", "Cinzel (Epic Chapter Title)"),
]


def _compute_streak(
    days: list[str],
    year: int | None = None,
    month: int | None = None,
) -> tuple[int, dict]:
    today = date.today()
    target_year = year or today.year
    target_month = month or today.month
    if target_month < 1:
        target_year -= 1
        target_month = 12
    elif target_month > 12:
        target_year += 1
        target_month = 1

    day_set = set(days)
    streak = 0
    cursor = today
    if cursor.isoformat() not in day_set:
        cursor = date.fromordinal(today.toordinal() - 1)
    while cursor.isoformat() in day_set:
        streak += 1
        cursor = date.fromordinal(cursor.toordinal() - 1)

    cal = calendar.Calendar(firstweekday=6)
    month_weeks = cal.monthdatescalendar(target_year, target_month)
    cal_info = {
        "year": target_year,
        "month": target_month,
        "month_label": date(target_year, target_month, 1).strftime("%B %Y"),
        "today_iso": today.isoformat(),
        "weeks": month_weeks,
        "active_days": day_set,
    }
    return streak, cal_info


def _redirect_target(request: Request, fallback: str = "/author") -> str:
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
    theme, active_role, *_, sticky_notes, _, _ = load_store()
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context=_base_context(request, theme, active_role, sticky_notes, "login"),
    )


@app.post("/role")
def set_role(role: RoleMode = Form(...)):
    theme, _, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks = load_store()
    save_store(theme, role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
    return RedirectResponse(url=_role_route(role), status_code=303)


@app.post("/theme")
def set_theme(request: Request, theme: ThemeMode = Form(...)):
    _, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks = load_store()
    save_store(theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
    return RedirectResponse(url=_redirect_target(request), status_code=303)


@app.get("/author", response_class=HTMLResponse)
def author_page(
    request: Request,
    chapter_id: str | None = None,
    cal_year: int | None = None,
    cal_month: int | None = None,
    c_gender: str = "any",
    c_species: str = "human",
    c_nat: str = "any",
    c_rel: str = "any",
    c_start: str = "",
    c_end: str = "",
    c_mid: int = 0,
    c_gen: int = 0,
    p_vibe: str = "fantasy",
    p_type: str = "city",
    p_start: str = "",
    p_end: str = "",
    p_gen: int = 0,
):
    theme, active_role, books, _, _, _, chapters, _, map_spec, sticky_notes, streak_days, soundtracks = load_store()
    active_chapter = next((c for c in chapters if c.id == chapter_id), None) or (chapters[0] if chapters else None)
    completed_chapters = [c for c in chapters if c.is_completed]
    primary_soundtrack = next((s for s in soundtracks.values() if s.is_primary), None)
    embed_url = spotify_embed_url(str(primary_soundtrack.external_url)) if primary_soundtrack else None

    char_names = (
        generate_character_names(
            gender=c_gender,
            species=c_species,
            nationality=c_nat,
            religion=c_rel,
            starts_with=c_start,
            ends_with=c_end,
            include_middle=bool(c_mid),
            count=6,
        )
        if c_gen
        else []
    )
    place_names = (
        generate_place_names(
            vibe=p_vibe,
            place_type=p_type,
            starts_with=p_start,
            ends_with=p_end,
            count=6,
        )
        if p_gen
        else []
    )
    streak_count, cal_info = _compute_streak(streak_days, cal_year, cal_month)

    ctx = _base_context(request, theme, active_role, sticky_notes, "author")
    ctx.update(
        {
            "books": list(books.values()),
            "chapters": chapters,
            "completed_chapters": completed_chapters,
            "active_chapter": active_chapter,
            "font_options": FONT_OPTIONS,
            "char_names": char_names,
            "place_names": place_names,
            "c_gender": c_gender,
            "c_species": c_species,
            "c_nat": c_nat,
            "c_rel": c_rel,
            "c_start": c_start,
            "c_end": c_end,
            "c_mid": c_mid,
            "p_vibe": p_vibe,
            "p_type": p_type,
            "p_start": p_start,
            "p_end": p_end,
            "map_spec": map_spec,
            "streak_count": streak_count,
            "cal_info": cal_info,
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
    is_completed: str = Form(""),
):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks = load_store()
    valid_fonts = {k for k, _ in FONT_OPTIONS}
    chosen_font = font_key if font_key in valid_fonts else "garamond"
    completed_flag = is_completed == "on"

    if chapter_id:
        for ch in chapters:
            if ch.id == chapter_id:
                ch.book_id = book_id if book_id in books else ch.book_id
                ch.title = title.strip() or ch.title
                ch.body = body
                ch.font_key = chosen_font
                ch.is_completed = completed_flag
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
                is_completed=completed_flag,
            )
        )

    today_iso = date.today().isoformat()
    if today_iso not in streak_days:
        streak_days.append(today_iso)

    save_store(theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
    return RedirectResponse(url=f"/author?chapter_id={saved_id}", status_code=303)


@app.post("/streak/toggle")
def toggle_streak_day(
    day_iso: str = Form(...),
    cal_year: int = Form(0),
    cal_month: int = Form(0),
):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks = load_store()
    if day_iso in streak_days:
        streak_days = [d for d in streak_days if d != day_iso]
    else:
        streak_days.append(day_iso)
    save_store(theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
    query = f"?cal_year={cal_year}&cal_month={cal_month}" if cal_year and cal_month else ""
    return RedirectResponse(url=f"/author{query}#streak-calendar", status_code=303)


@app.post("/map/generate")
def generate_map(
    region_name: str = Form("The Glass Reach"),
    style: str = Form("fantasy"),
    seed: int = Form(0),
    places_raw: str = Form(""),
):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, old_map, sticky_notes, streak_days, soundtracks = load_store()
    chosen_seed = seed if seed > 0 else random.randint(100, 9999)

    names = [line.strip() for line in places_raw.splitlines() if line.strip()][:16]
    if not names:
        names = [p.name for p in old_map.places][:16] or generate_place_names(vibe=style, count=5)

    places = [
        MapPlace(
            name=name,
            x=round(random.uniform(16.0, 84.0), 1),
            y=round(random.uniform(18.0, 82.0), 1),
        )
        for name in names
    ]
    map_spec = MapSpec(
        seed=chosen_seed,
        style=style if style in {"fantasy", "whimsy", "pressroom"} else "fantasy",
        region_name=region_name.strip() or "Unnamed Realm",
        places=places,
    )
    save_store(theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
    return RedirectResponse(url="/author#map-visualizer", status_code=303)


@app.post("/map/pin")
async def move_map_pin(request: Request):
    data = await request.json()
    idx = int(data.get("index", -1))
    x = max(4.0, min(96.0, float(data.get("x", 50.0))))
    y = max(6.0, min(94.0, float(data.get("y", 50.0))))

    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks = load_store()
    if 0 <= idx < len(map_spec.places):
        map_spec.places[idx].x = round(x, 1)
        map_spec.places[idx].y = round(y, 1)
        save_store(theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
        return JSONResponse({"ok": True})
    return JSONResponse({"ok": False}, status_code=400)


@app.post("/notes")
def add_sticky_note(request: Request, text: str = Form(...), color: str = Form("amber")):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks = load_store()
    if text.strip():
        sticky_notes.insert(
            0,
            StickyNote(
                id=f"n-{uuid4().hex[:6]}",
                text=text.strip(),
                color=color if color in {"amber", "sage", "rose"} else "amber",
            ),
        )
        save_store(theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
    return RedirectResponse(url=_redirect_target(request), status_code=303)


@app.post("/notes/{note_id}/delete")
def delete_sticky_note(request: Request, note_id: str):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks = load_store()
    sticky_notes = [n for n in sticky_notes if n.id != note_id]
    save_store(theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
    return RedirectResponse(url=_redirect_target(request), status_code=303)


@app.get("/reader", response_class=HTMLResponse)
def reader_page(request: Request):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks = load_store()

    def entries_for(status: ShelfStatus):
        return [
            {"item": shelf[bid], "book": books[bid]}
            for bid in shelf_order
            if bid in books and bid in shelf and shelf[bid].status == status
        ]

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


@app.get("/artist", response_class=HTMLResponse)
def artist_page(request: Request):
    theme, active_role, books, *_, covers, _, sticky_notes, _, _ = load_store()
    ctx = _base_context(request, theme, active_role, sticky_notes, "artist")
    ctx.update({"books": list(books.values()), "covers": covers})
    return templates.TemplateResponse(request=request, name="artist.html", context=ctx)


@app.post("/soundtrack")
def set_soundtrack(
    request: Request,
    book_id: str = Form("b1"),
    mood_label: str = Form("Late-night draft"),
    external_url: str = Form(...),
):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks = load_store()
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
        save_store(theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
    return RedirectResponse(url=_redirect_target(request), status_code=303)