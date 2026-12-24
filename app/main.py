import calendar
import logging
import os
import random
import secrets
from datetime import date
from uuid import uuid4
from urllib.parse import quote

from fastapi import FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import cloud
from app.generators import generate_character_names, generate_place_names
from app.community import (
    AccountAlreadyExistsError,
    AccountSession,
    CommunityPermissionError,
    UpdateNotFoundError,
    add_comment as add_update_comment,
    authenticate_account,
    create_session as create_account_session,
    create_update as create_community_update,
    end_session,
    get_session as get_account_session,
    initialize_community_store,
    list_updates,
    register_account,
    set_session_role,
    validate_registration,
)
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
from app.pinterest import (
    PINTEREST_SESSION_COOKIE,
    PinterestError,
    api_get as pinterest_api_get,
    authorization_url as pinterest_authorization_url,
    create_session as create_pinterest_session,
    exchange_code as exchange_pinterest_code,
    forget_session as forget_pinterest_session,
    is_configured as pinterest_is_configured,
    revoke_tokens as revoke_pinterest_tokens,
    session_cookie_max_age as pinterest_cookie_max_age,
    session_exists as pinterest_session_exists,
)
from app.spotify import spotify_embed_url
from app.storage import load_store, save_store

app = FastAPI(title="Inkrealm")
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")
cloud.validate_configuration()
initialize_community_store()
logger = logging.getLogger(__name__)
PINTEREST_STATE_COOKIE = "inkrealm_pinterest_state"
ACCOUNT_SESSION_COOKIE = "inkrealm_account_session"
ACCOUNT_REFRESH_COOKIE = "inkrealm_account_refresh"
ACCOUNT_ROLE_COOKIE = "inkrealm_active_role"
ACCOUNT_REFRESH_LIFETIME_SECONDS = 30 * 24 * 60 * 60


@app.exception_handler(cloud.CloudServiceError)
async def cloud_service_error_handler(_request: Request, _error: cloud.CloudServiceError):
    logger.warning(
        "Cloud service returned HTTP %s while handling %s.",
        _error.status_code,
        _request.method,
    )
    return JSONResponse(
        {"detail": "Inkrealm could not reach its cloud data service. Please try again."},
        status_code=503,
    )

ROLE_PATHS = {
    "/author": "author",
    "/chapters": "author",
    "/streak": "author",
    "/map": "author",
    "/notes": "author",
    "/pinterest": "author",
    "/reader": "reader",
    "/books": "reader",
    "/shelf": "reader",
    "/artist": "artist",
    "/covers": "artist",
}
PUBLIC_PATHS = {"/", "/login", "/signup", "/privacy", "/favicon.ico"}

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
    account: AccountSession | None = getattr(request.state, "account", None)
    active_role = RoleMode(account.role) if account else active_role
    return {
        "request": request,
        "theme": theme.value,
        "themes": THEMES,
        "active_role": active_role.value,
        "sticky_notes": sticky_notes,
        "page_key": page_key,
        "account": account,
        "updates": list_updates(account.role) if account else [],
    }


def _role_route(role: RoleMode) -> str:
    return {
        RoleMode.READER: "/reader",
        RoleMode.AUTHOR: "/author",
        RoleMode.ARTIST: "/artist",
    }[role]


def _current_account(request: Request) -> AccountSession:
    account = getattr(request.state, "account", None)
    if account is None:
        raise HTTPException(status_code=401, detail="Sign in to continue.")
    return account


def _load_account_store(request: Request):
    return load_store(_current_account(request).workspace_id)


def _save_account_store(request: Request, *values) -> None:
    save_store(*values, workspace_id=_current_account(request).workspace_id)


def _role_for_path(path: str) -> str | None:
    for prefix, role in ROLE_PATHS.items():
        if path == prefix or path.startswith(prefix + "/"):
            return role
    return None


@app.middleware("http")
async def account_access_middleware(request: Request, call_next):
    path = request.url.path
    if path.startswith("/static/"):
        return await call_next(request)

    cloud_session = None
    invalid_cloud_session = False
    if cloud.is_enabled():
        role = request.cookies.get(ACCOUNT_ROLE_COOKIE, "author")
        account_token = request.cookies.get(ACCOUNT_SESSION_COOKIE)
        refresh_token = request.cookies.get(ACCOUNT_REFRESH_COOKIE)
        user = cloud.get_authenticated_user(account_token) if account_token else None
        if user is None and refresh_token:
            try:
                cloud_session = cloud.refresh_session(refresh_token)
            except cloud.CloudServiceError as error:
                if error.status_code in (400, 401):
                    invalid_cloud_session = True
                else:
                    raise
            if cloud_session is not None:
                user = cloud_session.get("user")
                if not isinstance(user, dict):
                    access_token = cloud_session.get("access_token")
                    user = (
                        cloud.get_authenticated_user(access_token)
                        if isinstance(access_token, str)
                        else None
                    )
                if user is None:
                    invalid_cloud_session = True
        elif user is None and account_token:
            invalid_cloud_session = True
        account = _account_from_auth_user(user, role) if isinstance(user, dict) else None
    else:
        account = get_account_session(request.cookies.get(ACCOUNT_SESSION_COOKIE))
    request.state.account = account
    request.state.cloud_session = cloud_session
    if path not in PUBLIC_PATHS:
        if account is None:
            response = RedirectResponse(url="/login", status_code=303)
            if invalid_cloud_session:
                _delete_cloud_session_cookies(response)
            return response
        required_role = _role_for_path(path)
        if required_role and account.role != required_role:
            response = RedirectResponse(
                url=_role_route(RoleMode(account.role)),
                status_code=303,
            )
            if cloud_session is not None:
                _set_cloud_session_cookies(response, request, cloud_session, RoleMode(account.role))
            return response
        if path == "/soundtrack" and account.role not in {"author", "reader"}:
            response = RedirectResponse(url=_role_route(RoleMode(account.role)), status_code=303)
            if cloud_session is not None:
                _set_cloud_session_cookies(response, request, cloud_session, RoleMode(account.role))
            return response

    response = await call_next(request)
    if getattr(request.state, "clear_cloud_session", False) or invalid_cloud_session:
        _delete_cloud_session_cookies(response)
    elif cloud_session is not None and account is not None:
        _set_cloud_session_cookies(response, request, cloud_session, RoleMode(account.role))
    if account is not None:
        response.headers["Cache-Control"] = "no-store"
    return response


def _cookie_secure(request: Request) -> bool:
    return request.url.scheme == "https" or bool(os.getenv("K_SERVICE"))


def _set_account_cookie(response, request: Request, token: str) -> None:
    response.set_cookie(
        ACCOUNT_SESSION_COOKIE,
        token,
        max_age=30 * 24 * 60 * 60,
        httponly=True,
        secure=_cookie_secure(request),
        samesite="lax",
        path="/",
    )


def _set_cloud_session_cookies(response, request: Request, session: dict, role: RoleMode) -> None:
    access_token = session.get("access_token")
    refresh_token = session.get("refresh_token")
    expires_in = session.get("expires_in")
    if (
        not isinstance(access_token, str)
        or not isinstance(refresh_token, str)
        or not isinstance(expires_in, int)
        or expires_in <= 0
    ):
        raise cloud.CloudServiceError(502, "/auth/v1/token")
    secure = request.url.scheme == "https"
    response.set_cookie(
        ACCOUNT_SESSION_COOKIE,
        access_token,
        max_age=expires_in,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        ACCOUNT_REFRESH_COOKIE,
        refresh_token,
        max_age=ACCOUNT_REFRESH_LIFETIME_SECONDS,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        ACCOUNT_ROLE_COOKIE,
        role.value,
        max_age=ACCOUNT_REFRESH_LIFETIME_SECONDS,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )


def _delete_cloud_session_cookies(response) -> None:
    response.delete_cookie(ACCOUNT_SESSION_COOKIE, path="/")
    response.delete_cookie(ACCOUNT_REFRESH_COOKIE, path="/")
    response.delete_cookie(ACCOUNT_ROLE_COOKIE, path="/")


def _account_from_auth_user(user: dict, role: str) -> AccountSession:
    user_id = user.get("id")
    email = user.get("email")
    metadata = user.get("user_metadata")
    display_name = metadata.get("display_name") if isinstance(metadata, dict) else None
    if not isinstance(user_id, str) or not isinstance(email, str):
        raise cloud.CloudServiceError(502, "/auth/v1/user")
    chosen_role = role if role in {"author", "reader", "artist"} else "author"
    return AccountSession(
        user_id=user_id,
        email=email,
        display_name=display_name if isinstance(display_name, str) and display_name else email,
        role=chosen_role,
        workspace_id=user_id,
    )


@app.get("/", response_class=HTMLResponse)
def root_redirect(request: Request):
    account = getattr(request.state, "account", None)
    if account is None:
        return RedirectResponse(url="/login", status_code=303)
    return RedirectResponse(url=_role_route(RoleMode(account.role)), status_code=303)


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    account = getattr(request.state, "account", None)
    if account is not None:
        return RedirectResponse(url=_role_route(RoleMode(account.role)), status_code=303)
    theme = load_store("legacy")[0]
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context=_base_context(request, theme, RoleMode.AUTHOR, [], "login")
        | {
            "login_error": request.query_params.get("error", ""),
            "email_verified": request.query_params.get("verified") == "1",
            "signup_mode": request.query_params.get("mode") == "signup",
        },
    )


@app.post("/login")
def login_account(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    role: RoleMode = Form(...),
):
    account = getattr(request.state, "account", None)
    if account is not None:
        return RedirectResponse(url=_role_route(RoleMode(account.role)), status_code=303)
    if cloud.is_enabled():
        try:
            session = cloud.sign_in(email, password)
        except cloud.CloudServiceError as error:
            if error.status_code not in (400, 401, 422):
                raise
            return RedirectResponse(url="/login?error=invalid-login", status_code=303)
        user = session.get("user")
        if not isinstance(user, dict):
            raise cloud.CloudServiceError(502, "/auth/v1/token")
        response = RedirectResponse(url=_role_route(role), status_code=303)
        _set_cloud_session_cookies(response, request, session, role)
    else:
        user_id = authenticate_account(email, password)
        if user_id is None:
            return RedirectResponse(url="/login?error=invalid-login", status_code=303)
        token = create_account_session(user_id, role.value)
        response = RedirectResponse(url=_role_route(role), status_code=303)
        _set_account_cookie(response, request, token)
    return response


@app.post("/signup")
def signup_account(
    request: Request,
    display_name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    confirm_password: str = Form(...),
    role: RoleMode = Form(...),
):
    account = getattr(request.state, "account", None)
    if account is not None:
        return RedirectResponse(url=_role_route(RoleMode(account.role)), status_code=303)
    if password != confirm_password:
        return RedirectResponse(url="/login?mode=signup&error=password-mismatch", status_code=303)
    try:
        normalized_email, normalized_name = validate_registration(email, display_name, password)
    except ValueError:
        return RedirectResponse(url="/login?mode=signup&error=invalid-signup", status_code=303)
    if cloud.is_enabled():
        try:
            session = cloud.sign_up(normalized_email, password, normalized_name)
        except cloud.CloudServiceError as error:
            if error.status_code not in (400, 422):
                raise
            return RedirectResponse(url="/login?mode=signup&error=invalid-signup", status_code=303)
        user = session.get("user")
        access_token = session.get("access_token")
        refresh_token = session.get("refresh_token")
        identities = user.get("identities") if isinstance(user, dict) else None
        if identities == []:
            return RedirectResponse(
                url="/login?mode=signup&error=account-exists",
                status_code=303,
            )
        if (
            isinstance(user, dict)
            and isinstance(access_token, str)
            and isinstance(refresh_token, str)
            and isinstance(session.get("expires_in"), int)
        ):
            response = RedirectResponse(url=_role_route(role), status_code=303)
            _set_cloud_session_cookies(response, request, session, role)
            return response
        return RedirectResponse(
            url="/login?mode=signup&error=verification-sent",
            status_code=303,
        )
    try:
        user_id = register_account(normalized_email, normalized_name, password)
    except AccountAlreadyExistsError:
        return RedirectResponse(url="/login?mode=signup&error=account-exists", status_code=303)
    except ValueError:
        return RedirectResponse(url="/login?mode=signup&error=invalid-signup", status_code=303)
    token = create_account_session(user_id, role.value)
    response = RedirectResponse(url=_role_route(role), status_code=303)
    _set_account_cookie(response, request, token)
    return response


@app.post("/role")
def set_role(request: Request, role: RoleMode = Form(...)):
    if cloud.is_enabled():
        _current_account(request)
        response = RedirectResponse(url=_role_route(role), status_code=303)
        response.set_cookie(
            ACCOUNT_ROLE_COOKIE,
            role.value,
            max_age=ACCOUNT_REFRESH_LIFETIME_SECONDS,
            httponly=True,
            secure=_cookie_secure(request),
            samesite="lax",
            path="/",
        )
        return response
    token = request.cookies.get(ACCOUNT_SESSION_COOKIE)
    if not token or not set_session_role(token, role.value):
        raise HTTPException(status_code=401, detail="Your sign-in expired. Please sign in again.")
    return RedirectResponse(url=_role_route(role), status_code=303)


@app.post("/logout")
def logout_account(request: Request):
    if cloud.is_enabled():
        cloud_session = getattr(request.state, "cloud_session", None)
        access_token = (
            cloud_session.get("access_token")
            if isinstance(cloud_session, dict)
            else request.cookies.get(ACCOUNT_SESSION_COOKIE)
        )
        if access_token:
            cloud.sign_out(access_token)
        request.state.clear_cloud_session = True
    else:
        end_session(request.cookies.get(ACCOUNT_SESSION_COOKIE))
    forget_pinterest_session(request.cookies.get(PINTEREST_SESSION_COOKIE))
    response = RedirectResponse(url="/login", status_code=303)
    response.delete_cookie(ACCOUNT_SESSION_COOKIE, path="/")
    response.delete_cookie(ACCOUNT_REFRESH_COOKIE, path="/")
    response.delete_cookie(ACCOUNT_ROLE_COOKIE, path="/")
    response.delete_cookie(PINTEREST_SESSION_COOKIE, path="/")
    return response


@app.post("/updates")
def post_update(
    request: Request,
    title: str = Form(""),
    body: str = Form(...),
):
    account = _current_account(request)
    try:
        create_community_update(
            account.user_id,
            account.role,
            title,
            body,
            display_name=account.display_name,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return RedirectResponse(url=_role_route(RoleMode(account.role)) + "#community-updates", status_code=303)


@app.post("/updates/{update_id}/comments")
def reply_to_update(
    request: Request,
    update_id: str,
    body: str = Form(...),
):
    account = _current_account(request)
    try:
        add_update_comment(
            update_id,
            account.user_id,
            account.role,
            body,
            display_name=account.display_name,
        )
    except CommunityPermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except UpdateNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return RedirectResponse(url=_role_route(RoleMode(account.role)) + "#community-updates", status_code=303)


@app.post("/theme")
def set_theme(request: Request, theme: ThemeMode = Form(...)):
    _, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks = _load_account_store(request)
    _save_account_store(request, theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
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
    theme, active_role, books, _, _, _, chapters, _, map_spec, sticky_notes, streak_days, soundtracks = _load_account_store(request)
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
            "pinterest_configured": pinterest_is_configured(),
            "pinterest_connected": pinterest_session_exists(
                request.cookies.get(PINTEREST_SESSION_COOKIE)
            ),
            "pinterest_status": request.query_params.get("pinterest", ""),
        }
    )
    return templates.TemplateResponse(request=request, name="author.html", context=ctx)


@app.get("/pinterest/connect")
def pinterest_connect(request: Request):
    if not pinterest_is_configured():
        return RedirectResponse(url="/author?pinterest=not-configured", status_code=303)

    state = secrets.token_urlsafe(32)
    response = RedirectResponse(url=pinterest_authorization_url(state), status_code=302)
    response.set_cookie(
        PINTEREST_STATE_COOKIE,
        state,
        max_age=600,
        httponly=True,
        secure=_cookie_secure(request),
        samesite="lax",
        path="/pinterest/callback",
    )
    return response


@app.get("/pinterest/callback")
async def pinterest_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    expected_state = request.cookies.get(PINTEREST_STATE_COOKIE, "")
    if not expected_state or not state or not secrets.compare_digest(expected_state, state):
        raise HTTPException(status_code=400, detail="Pinterest authorization state did not match. Try connecting again.")
    if error:
        response = RedirectResponse(url="/author?pinterest=denied", status_code=303)
        response.delete_cookie(PINTEREST_STATE_COOKIE, path="/pinterest/callback")
        return response
    if not code:
        raise HTTPException(status_code=400, detail="Pinterest did not return an authorization code.")

    try:
        token_response = await exchange_pinterest_code(code)
        session_id, max_age = create_pinterest_session(token_response)
    except PinterestError as exception:
        raise HTTPException(status_code=exception.status_code, detail=str(exception)) from exception

    response = RedirectResponse(url="/author?pinterest=connected", status_code=303)
    response.set_cookie(
        PINTEREST_SESSION_COOKIE,
        session_id,
        max_age=max_age,
        httponly=True,
        secure=_cookie_secure(request),
        samesite="lax",
        path="/",
    )
    response.delete_cookie(PINTEREST_STATE_COOKIE, path="/pinterest/callback")
    return response


@app.post("/pinterest/disconnect")
async def pinterest_disconnect(request: Request):
    session_id = request.cookies.get(PINTEREST_SESSION_COOKIE)
    tokens = forget_pinterest_session(session_id)
    warning = await revoke_pinterest_tokens(tokens) if tokens else None
    status = "disconnected-with-warning" if warning else "disconnected"
    response = RedirectResponse(url=f"/author?pinterest={status}", status_code=303)
    response.delete_cookie(PINTEREST_SESSION_COOKIE, path="/")
    return response


def _require_pinterest_session(request: Request) -> str:
    session_id = request.cookies.get(PINTEREST_SESSION_COOKIE)
    if not pinterest_session_exists(session_id):
        raise HTTPException(status_code=401, detail="Connect Pinterest to search Pins or view your boards.")
    return session_id


def _pinterest_pin_summary(pin: dict) -> dict | None:
    pin_id = pin.get("id")
    if not isinstance(pin_id, str) or not pin_id:
        return None

    def image_area(image: dict) -> int:
        width = image.get("width")
        height = image.get("height")
        if not isinstance(width, int) or not isinstance(height, int):
            return 0
        return width * height

    media = pin.get("media")
    images = media.get("images") if isinstance(media, dict) else None
    image_data = []
    if isinstance(images, dict):
        image_data = [image for image in images.values() if isinstance(image, dict)]
    elif isinstance(images, list):
        image_data = [image for image in images if isinstance(image, dict)]
    image_data.sort(key=image_area, reverse=True)
    image_url = next(
        (
            image.get("url")
            for image in image_data
            if isinstance(image.get("url"), str) and image["url"].startswith("https://")
        ),
        "",
    )
    title = pin.get("title")
    description = pin.get("description")
    alt_text = pin.get("alt_text")
    return {
        "id": pin_id,
        "title": title if isinstance(title, str) else "",
        "description": description if isinstance(description, str) else "",
        "alt_text": alt_text if isinstance(alt_text, str) else (title if isinstance(title, str) else "Pinterest Pin"),
        "image_url": image_url,
        "source_url": f"https://www.pinterest.com/pin/{quote(pin_id, safe='')}/",
    }


def _pinterest_items(payload: dict) -> list:
    items = payload.get("items")
    if not isinstance(items, list):
        raise HTTPException(status_code=502, detail="Pinterest returned an invalid list response.")
    return items


def _pinterest_json_response(request: Request, session_id: str, payload: dict) -> JSONResponse:
    response = JSONResponse(payload, headers={"Cache-Control": "no-store"})
    response.set_cookie(
        PINTEREST_SESSION_COOKIE,
        session_id,
        max_age=pinterest_cookie_max_age(session_id),
        httponly=True,
        secure=_cookie_secure(request),
        samesite="lax",
        path="/",
    )
    return response


@app.get("/pinterest/search")
async def pinterest_search(request: Request, query: str = Query(min_length=1, max_length=100)):
    session_id = _require_pinterest_session(request)
    query = query.strip()
    if not query:
        raise HTTPException(status_code=422, detail="Enter a search term.")
    try:
        payload = await pinterest_api_get(
            session_id,
            "search/pins",
            {"query": query, "page_size": 25},
        )
    except PinterestError as exception:
        raise HTTPException(status_code=exception.status_code, detail=str(exception)) from exception
    pins = [
        summary
        for pin in _pinterest_items(payload)
        if isinstance(pin, dict) and (summary := _pinterest_pin_summary(pin)) is not None
    ]
    return _pinterest_json_response(request, session_id, {"items": pins})


@app.get("/pinterest/boards")
async def pinterest_boards(request: Request):
    session_id = _require_pinterest_session(request)
    try:
        payload = await pinterest_api_get(session_id, "boards", {"page_size": 50})
    except PinterestError as exception:
        raise HTTPException(status_code=exception.status_code, detail=str(exception)) from exception
    boards = [
        {
            "id": board["id"],
            "name": board.get("name") or "Untitled board",
            "description": board.get("description") or "",
        }
        for board in _pinterest_items(payload)
        if isinstance(board, dict) and isinstance(board.get("id"), str)
    ]
    return _pinterest_json_response(request, session_id, {"items": boards})


@app.get("/pinterest/boards/{board_id}/pins")
async def pinterest_board_pins(request: Request, board_id: str):
    session_id = _require_pinterest_session(request)
    if not board_id or len(board_id) > 100:
        raise HTTPException(status_code=400, detail="Invalid Pinterest board ID.")
    try:
        payload = await pinterest_api_get(
            session_id,
            f"boards/{quote(board_id, safe='')}/pins",
            {"page_size": 25},
        )
    except PinterestError as exception:
        raise HTTPException(status_code=exception.status_code, detail=str(exception)) from exception
    pins = [
        summary
        for pin in _pinterest_items(payload)
        if isinstance(pin, dict) and (summary := _pinterest_pin_summary(pin)) is not None
    ]
    return _pinterest_json_response(request, session_id, {"items": pins})


@app.get("/privacy", response_class=HTMLResponse)
def privacy_page(request: Request):
    if getattr(request.state, "account", None):
        theme, active_role, *_, sticky_notes, _, _ = _load_account_store(request)
    else:
        theme, active_role, *_, sticky_notes, _, _ = load_store("legacy")
    return templates.TemplateResponse(
        request=request,
        name="privacy.html",
        context=_base_context(request, theme, active_role, sticky_notes, "privacy"),
    )


@app.post("/chapters/save")
def save_chapter(
    request: Request,
    chapter_id: str = Form(""),
    book_id: str = Form("b1"),
    title: str = Form(...),
    body: str = Form(""),
    font_key: str = Form("garamond"),
    is_completed: str = Form(""),
):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks = _load_account_store(request)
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

    _save_account_store(request, theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
    return RedirectResponse(url=f"/author?chapter_id={saved_id}", status_code=303)


@app.post("/streak/toggle")
def toggle_streak_day(
    request: Request,
    day_iso: str = Form(...),
    cal_year: int = Form(0),
    cal_month: int = Form(0),
):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks = _load_account_store(request)
    if day_iso in streak_days:
        streak_days = [d for d in streak_days if d != day_iso]
    else:
        streak_days.append(day_iso)
    _save_account_store(request, theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
    query = f"?cal_year={cal_year}&cal_month={cal_month}" if cal_year and cal_month else ""
    return RedirectResponse(url=f"/author{query}#streak-calendar", status_code=303)


@app.post("/map/generate")
def generate_map(
    request: Request,
    region_name: str = Form("The Glass Reach"),
    style: str = Form("fantasy"),
    seed: int = Form(0),
    places_raw: str = Form(""),
):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, old_map, sticky_notes, streak_days, soundtracks = _load_account_store(request)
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
    _save_account_store(request, theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
    return RedirectResponse(url="/author#map-visualizer", status_code=303)


@app.post("/map/pin")
async def move_map_pin(request: Request):
    data = await request.json()
    idx = int(data.get("index", -1))
    x = max(4.0, min(96.0, float(data.get("x", 50.0))))
    y = max(6.0, min(94.0, float(data.get("y", 50.0))))

    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks = _load_account_store(request)
    if 0 <= idx < len(map_spec.places):
        map_spec.places[idx].x = round(x, 1)
        map_spec.places[idx].y = round(y, 1)
        _save_account_store(request, theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
        return JSONResponse({"ok": True})
    return JSONResponse({"ok": False}, status_code=400)


@app.post("/notes")
def add_sticky_note(request: Request, text: str = Form(...), color: str = Form("amber")):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks = _load_account_store(request)
    if text.strip():
        sticky_notes.insert(
            0,
            StickyNote(
                id=f"n-{uuid4().hex[:6]}",
                text=text.strip(),
                color=color if color in {"amber", "sage", "rose"} else "amber",
            ),
        )
        _save_account_store(request, theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
    return RedirectResponse(url=_redirect_target(request), status_code=303)


@app.post("/notes/{note_id}/delete")
def delete_sticky_note(request: Request, note_id: str):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks = _load_account_store(request)
    sticky_notes = [n for n in sticky_notes if n.id != note_id]
    _save_account_store(request, theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
    return RedirectResponse(url=_redirect_target(request), status_code=303)


@app.get("/reader", response_class=HTMLResponse)
def reader_page(request: Request):
    theme, active_role, books, shelf_order, _, shelf, _, _, _, sticky_notes, _, soundtracks = _load_account_store(request)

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
    playlists_by_book = {
        soundtrack.book_id: spotify_embed_url(str(soundtrack.external_url))
        for soundtrack in soundtracks.values()
    }
    ctx = _base_context(request, theme, active_role, sticky_notes, "reader")
    ctx.update(
        {
            "tbr_books": entries_for(ShelfStatus.TBR),
            "reading_books": entries_for(ShelfStatus.READING),
            "read_books": entries_for(ShelfStatus.READ),
            "recommended_entries": recommended_entries,
            "playlists_by_book": playlists_by_book,
        }
    )
    return templates.TemplateResponse(request=request, name="reader.html", context=ctx)


@app.post("/books")
def add_reader_book(
    request: Request,
    title: str = Form(..., max_length=160),
    author: str = Form(..., max_length=120),
    cover_artist: str = Form("", max_length=120),
):
    title = title.strip()
    author = author.strip()
    cover_artist = cover_artist.strip()
    if not title or not author:
        raise HTTPException(status_code=422, detail="Book title and author are required.")

    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks = _load_account_store(request)
    book_id = f"b-{uuid4().hex[:12]}"
    books[book_id] = Book(
        id=book_id,
        title=title,
        author=author,
        cover_artist=cover_artist or None,
    )
    shelf_order.append(book_id)
    shelf[book_id] = ShelfItem(book_id=book_id, status=ShelfStatus.TBR, position=len(shelf_order) - 1)
    _save_account_store(request, theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
    return RedirectResponse(url="/reader", status_code=303)


@app.get("/books/{book_id}", response_class=HTMLResponse)
def reader_book_page(request: Request, book_id: str):
    theme, active_role, books, _, _, shelf, _, _, _, sticky_notes, _, soundtracks = _load_account_store(request)
    book = books.get(book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="Book not found.")
    item = shelf.get(book_id, ShelfItem(book_id=book_id))
    soundtrack = next((track for track in soundtracks.values() if track.book_id == book_id), None)
    ctx = _base_context(request, theme, active_role, sticky_notes, "reader")
    ctx.update(
        {
            "book": book,
            "item": item,
            "soundtrack": soundtrack,
            "embed_url": spotify_embed_url(str(soundtrack.external_url)) if soundtrack else None,
            "playlist_error": request.query_params.get("error") == "invalid-playlist",
        }
    )
    return templates.TemplateResponse(request=request, name="reader_book.html", context=ctx)


@app.post("/books/{book_id}/review")
def save_book_review(
    request: Request,
    book_id: str,
    rating: int = Form(...),
    review: str = Form("", max_length=5000),
):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks = _load_account_store(request)
    if book_id not in books:
        raise HTTPException(status_code=404, detail="Book not found.")
    if not 1 <= rating <= 5:
        raise HTTPException(status_code=422, detail="Choose a rating from one to five stars.")
    item = shelf.setdefault(book_id, ShelfItem(book_id=book_id))
    item.rating = rating
    item.review = review.strip()
    if book_id not in shelf_order:
        shelf_order.append(book_id)
    _save_account_store(request, theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
    return RedirectResponse(url=f"/books/{book_id}#rating", status_code=303)


@app.post("/books/{book_id}/soundtrack")
def save_book_soundtrack(
    request: Request,
    book_id: str,
    mood_label: str = Form("", max_length=80),
    external_url: str = Form(...),
):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks = _load_account_store(request)
    if book_id not in books:
        raise HTTPException(status_code=404, detail="Book not found.")
    embed_url = spotify_embed_url(external_url)
    if embed_url is None:
        return RedirectResponse(url=f"/books/{book_id}?error=invalid-playlist", status_code=303)

    existing_key = next((key for key, track in soundtracks.items() if track.book_id == book_id), None)
    existing = soundtracks.get(existing_key) if existing_key else None
    soundtrack_id = existing_key or f"st-{uuid4().hex[:12]}"
    playlist_id = embed_url.rsplit("/", 1)[-1]
    soundtracks[soundtrack_id] = Soundtrack(
        id=soundtrack_id,
        book_id=book_id,
        mood_label=mood_label.strip() or "Book playlist",
        external_url=external_url.strip(),
        spotify_playlist_id=playlist_id,
        is_primary=existing.is_primary if existing else False,
    )
    if book_id not in shelf:
        shelf[book_id] = ShelfItem(book_id=book_id)
    if book_id not in shelf_order:
        shelf_order.append(book_id)
    _save_account_store(request, theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
    return RedirectResponse(url=f"/books/{book_id}", status_code=303)


@app.post("/shelf/reorder")
async def reorder_reader_shelf(request: Request):
    data = await request.json()
    if not isinstance(data, dict):
        raise HTTPException(status_code=422, detail="Invalid shelf order.")
    order = data.get("order")
    moved_book_id = data.get("moved_book_id")
    status_value = data.get("status")
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks = _load_account_store(request)
    if (
        not isinstance(order, list)
        or any(not isinstance(book_id, str) for book_id in order)
        or len(order) != len(books)
        or set(order) != set(books)
        or not isinstance(moved_book_id, str)
        or moved_book_id not in books
    ):
        raise HTTPException(status_code=422, detail="Shelf order must include every book exactly once.")
    if not isinstance(status_value, str):
        raise HTTPException(status_code=422, detail="Choose a valid shelf.")
    try:
        moved_status = ShelfStatus(status_value)
    except ValueError as error:
        raise HTTPException(status_code=422, detail="Choose a valid shelf.") from error

    positions: dict[ShelfStatus, int] = {status: 0 for status in ShelfStatus}
    for book_id in order:
        item = shelf.setdefault(book_id, ShelfItem(book_id=book_id))
        if book_id == moved_book_id:
            item.status = moved_status
        item.position = positions[item.status]
        positions[item.status] += 1
    shelf_order = order
    _save_account_store(request, theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
    return JSONResponse({"ok": True})


@app.post("/shelf/{book_id}/reread")
def mark_book_reread(request: Request, book_id: str):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks = _load_account_store(request)
    if book_id not in books:
        raise HTTPException(status_code=404, detail="Book not found.")
    item = shelf.setdefault(book_id, ShelfItem(book_id=book_id))
    item.reread_count += 1
    _save_account_store(request, theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
    return RedirectResponse(url="/reader", status_code=303)


@app.post("/shelf/{book_id}/recommend")
def toggle_book_recommendation(request: Request, book_id: str):
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks = _load_account_store(request)
    if book_id not in books:
        raise HTTPException(status_code=404, detail="Book not found.")
    item = shelf.setdefault(book_id, ShelfItem(book_id=book_id))
    item.recommended = not item.recommended
    _save_account_store(request, theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
    return RedirectResponse(url="/reader", status_code=303)


@app.get("/artist", response_class=HTMLResponse)
def artist_page(request: Request):
    theme, active_role, books, *_, covers, _, sticky_notes, _, _ = _load_account_store(request)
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
    theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks = _load_account_store(request)
    if book_id not in books:
        raise HTTPException(status_code=404, detail="Book not found.")
    embed_url = spotify_embed_url(external_url)
    if embed_url is None:
        raise HTTPException(status_code=422, detail="Enter a valid Spotify playlist URL.")
    playlist_id = embed_url.rsplit("/", 1)[-1]
    existing_key = next((key for key, track in soundtracks.items() if track.book_id == book_id), None)
    soundtrack_id = existing_key or f"st-{uuid4().hex[:12]}"
    for existing in soundtracks.values():
        existing.is_primary = False
    soundtracks[soundtrack_id] = Soundtrack(
        id=soundtrack_id,
        book_id=book_id,
        mood_label=mood_label.strip() or "Soundtrack",
        external_url=external_url.strip(),
        spotify_playlist_id=playlist_id,
        is_primary=True,
    )
    _save_account_store(request, theme, active_role, books, shelf_order, snippets, shelf, chapters, covers, map_spec, sticky_notes, streak_days, soundtracks)
    return RedirectResponse(url=_redirect_target(request), status_code=303)