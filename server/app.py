"""kiekerun backend: serves the runner page and bridges it to intervals.icu.

Environment (set in Coolify, never in the repo or the page):
  INTERVALS_API_KEY, INTERVALS_ATHLETE_ID   intervals.icu access
  KIEKERUN_USER, KIEKERUN_PASSWORD          login for page + API: form at /login with a 60-day session cookie (HTTP Basic still accepted for scripts)
  TZ_NAME                                   default Europe/Berlin (what "today" means)
  MCP_TOKEN                                 secret path of the read-only coach connector (/mcp/<token>)
  TRUSTED_PROXY_HOPS                        reverse proxies in front (default 1: Coolify/Traefik), for the client IP
  RATE_FAILS / RATE_WINDOW_S / RATE_LOCKOUT_S   failed-login lockout (default 10 fails in 900 s -> 900 s lockout)
  MCP_ALLOW_WRITE                           1 lets the connector plan/delete calendar workouts (default: read-only)
  MCP_RATE_PER_MIN                          valid connector requests per IP per minute (default 60)
  OPENROUTER_API_KEY, OPENROUTER_AUDIO_MODEL   optional: speech-to-text for the feedback note (like kieke.app)
  KIEKERUN_DB                               run archive (SQLite), default /data/kiekerun.db; mount a volume on /data

The API fails closed: without KIEKERUN_USER/KIEKERUN_PASSWORD every /api route
answers 503, so nobody can write to the calendar through a public URL.
"""
from __future__ import annotations

import os
import re
import secrets
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from urllib.parse import parse_qs, quote
from fastapi.security import HTTPBasic, HTTPBasicCredentials
import requests
from pydantic import BaseModel

from server import mcp as mcpmod
from server.ratelimit import FailLimiter, RateLimiter
from server.runstore import ID_RE, RunStore, run_id
from tcoach.calories import estimate_kcal
from tcoach.coach_data import summarize_zones
from tcoach.feedback import block_stats, build_description, parse_feedback
from tcoach.fit_writer import write_fit
from tcoach import mat as matmod
from tcoach.intervals_client import IntervalsClient, IntervalsError
from tcoach.intervals_text import parse_intervals_text
from server import login as loginmod
from tcoach.machine import has_errors, validate
from tcoach.models import Workout
from tcoach.outdoor import build_model, is_outdoor_text, parse_outdoor, to_treadmill
from tcoach.session import samples_from_log

ROOT = Path(__file__).resolve().parent.parent
basic = HTTPBasic(auto_error=False)


def _env_num(name: str, default: float) -> float:
    try:
        v = float(os.environ.get(name, ""))
        return v if v > 0 else default
    except ValueError:
        return default


FAILS = FailLimiter(int(_env_num("RATE_FAILS", 10)), _env_num("RATE_WINDOW_S", 900), _env_num("RATE_LOCKOUT_S", 900))
MCP_RATE = RateLimiter(int(_env_num("MCP_RATE_PER_MIN", 60)), 60)


def client_ip(request: Request) -> str:
    """Client address as seen by the first trusted proxy. X-Forwarded-For is appended to by each proxy,
    so only the entry TRUSTED_PROXY_HOPS from the right can be trusted; anything left of it is client-supplied."""
    hops = int(_env_num("TRUSTED_PROXY_HOPS", 1))
    parts = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    if len(parts) >= hops:
        return parts[-hops]
    return request.client.host if request.client else "unknown"


def _too_many(wait: int) -> HTTPException:
    return HTTPException(429, "too many attempts, try again later", headers={"Retry-After": str(wait)})


def authenticate(request: Request, c: HTTPBasicCredentials | None) -> bool:
    """True = logged in. Counts wrong credentials per IP and locks the IP out after too many.
    A request without credentials is the browser's normal first try and is not counted."""
    ip = client_ip(request)
    wait = FAILS.retry_after(ip)
    if wait:
        raise _too_many(wait)
    user, pw = _creds()
    if loginmod.valid(request.cookies.get(loginmod.COOKIE), user, pw):
        return True
    if c is None:
        return False
    if _check(c):
        FAILS.ok(ip)
        return True
    FAILS.fail(ip)
    return False
app = FastAPI(title="kiekerun", docs_url=None, redoc_url=None, openapi_url=None)


def _creds() -> tuple[str, str]:
    return os.environ.get("KIEKERUN_USER", ""), os.environ.get("KIEKERUN_PASSWORD", "")


def _check(c: HTTPBasicCredentials | None) -> bool:
    user, pw = _creds()
    return bool(c and user and pw
                and secrets.compare_digest(c.username.encode(), user.encode())
                and secrets.compare_digest(c.password.encode(), pw.encode()))


def _unauth(request: Request) -> HTTPException:
    """The pages' own fetch() calls send X-KR so a lapsed session never opens the browser's Basic popup."""
    h = {} if request.headers.get("x-kr") else {"WWW-Authenticate": 'Basic realm="kiekerun"'}
    return HTTPException(401, "login required", headers=h)


def _page_gate(request: Request, c: HTTPBasicCredentials | None):
    """None = go ahead; a redirect to the login form for browsers; 401 for everything else (scripts, tests)."""
    user, pw = _creds()
    if not (user and pw) or authenticate(request, c):
        return None
    if "text/html" in request.headers.get("accept", ""):
        return RedirectResponse("/login?next=" + quote(request.url.path), status_code=303)
    raise _unauth(request)


def require_login(request: Request, c: HTTPBasicCredentials | None = Depends(basic)):
    """Protects /api. Fails closed when no login is configured."""
    user, pw = _creds()
    if not (user and pw):
        raise HTTPException(503, "API disabled: set KIEKERUN_USER and KIEKERUN_PASSWORD")
    if not authenticate(request, c):
        raise _unauth(request)


def client() -> IntervalsClient:
    try:
        return IntervalsClient.from_env()
    except IntervalsError as exc:
        raise HTTPException(503, str(exc))


def today_local() -> str:
    return datetime.now(ZoneInfo(os.environ.get("TZ_NAME", "Europe/Berlin"))).date().isoformat()


def _intervals_call(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except IntervalsError as exc:
        # 401/403 from intervals.icu is a server config problem, not a login problem for the caller
        raise HTTPException(502, str(exc))


# ---------------------------------------------------------------- login form (session cookie)
def _set_cookie(request: Request, resp: Response) -> Response:
    user, pw = _creds()
    secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    resp.set_cookie(loginmod.COOKIE, loginmod.make(user, pw), max_age=loginmod.MAX_AGE, httponly=True,
                    samesite="lax", secure=secure, path="/")
    return resp


def _with_session(request: Request, resp: Response) -> Response:
    """Renews the cookie (rolling 60 days) whenever a page is opened with a valid one."""
    user, pw = _creds()
    if loginmod.valid(request.cookies.get(loginmod.COOKIE), user, pw):
        _set_cookie(request, resp)
    return resp


@app.get("/login")
def login_page(request: Request, next: str = "/"):
    user, pw = _creds()
    if not (user and pw):
        raise HTTPException(503, "login disabled: set KIEKERUN_USER and KIEKERUN_PASSWORD")
    nxt = loginmod.safe_next(next)
    if loginmod.valid(request.cookies.get(loginmod.COOKIE), user, pw):
        return RedirectResponse(nxt, status_code=303)
    return HTMLResponse(loginmod.page(nxt), headers={"Cache-Control": "no-store"})


@app.post("/login")
async def login_submit(request: Request):
    user, pw = _creds()
    if not (user and pw):
        raise HTTPException(503, "login disabled: set KIEKERUN_USER and KIEKERUN_PASSWORD")
    ip = client_ip(request)
    wait = FAILS.retry_after(ip)
    if wait:
        raise _too_many(wait)
    form = parse_qs((await request.body()).decode("utf-8", "replace"), keep_blank_values=True)
    got = lambda k: (form.get(k) or [""])[0]
    nxt = loginmod.safe_next(got("next"))
    if _check(HTTPBasicCredentials(username=got("username"), password=got("password"))):
        FAILS.ok(ip)
        return _set_cookie(request, RedirectResponse(nxt, status_code=303))
    FAILS.fail(ip)
    return HTMLResponse(loginmod.page(nxt, "Wrong username or password."), status_code=401,
                        headers={"Cache-Control": "no-store"})


@app.get("/logout")
def logout():
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(loginmod.COOKIE, path="/")
    return resp


# ---------------------------------------------------------------- page
@app.get("/")
def page(request: Request, c: HTTPBasicCredentials | None = Depends(basic)):
    gate = _page_gate(request, c)  # protect the page too once a login is configured
    return gate or _with_session(request, FileResponse(ROOT / "index.html", media_type="text/html", headers={"Cache-Control": "no-cache"}))


# ---------------------------------------------------------------- api
@app.get("/api/health", dependencies=[Depends(require_login)])
def health():
    """Connection test: can the server reach intervals.icu with the configured key?"""
    a = _intervals_call(client().athlete)
    return {"ok": True, "athlete_id": a.get("id"), "name": a.get("name")}


# ---------------------------------------------------------------- speech to text
_B64 = re.compile(r"^[A-Za-z0-9+/]+=*$")
OR_BASE = "https://openrouter.ai/api/v1"
TRANSCRIBE_PROMPT = ("Transcribe this voice message word for word, in the language it is spoken in. "
                     "Reply with the transcript only - no quotes, no comments. "
                     "If nothing is said, reply with an empty message.")


def _voice_cfg() -> tuple[str, str]:
    return os.environ.get("OPENROUTER_API_KEY", "").strip(), os.environ.get("OPENROUTER_AUDIO_MODEL", "").strip()


class TranscribeIn(BaseModel):
    audio: str  # base64 WAV, 16 kHz mono
    format: str = "wav"


@app.get("/api/voice", dependencies=[Depends(require_login)])
def voice_status():
    key, model = _voice_cfg()
    return {"enabled": bool(key and model)}


@app.post("/api/transcribe", dependencies=[Depends(require_login)])
def transcribe(body: TranscribeIn):
    key, model = _voice_cfg()
    if not (key and model):
        raise HTTPException(503, "Voice model is not configured (OPENROUTER_API_KEY / OPENROUTER_AUDIO_MODEL)")
    if body.format not in ("wav", "mp3") or len(body.audio) < 100 or len(body.audio) > 8 * 1024 * 1024 \
            or not _B64.match(body.audio):
        raise HTTPException(400, "Invalid audio")
    hdr = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    audio = {"data": body.audio, "format": body.format}
    try:
        r = requests.post(f"{OR_BASE}/audio/transcriptions", headers=hdr, timeout=60,
                          json={"model": model, "input_audio": audio})
        if r.ok:
            return {"text": (r.json().get("text") or "").strip()}
        if r.status_code in (402, 429):
            raise HTTPException(502, "Transcription unavailable (credits or rate limit)")
        r = requests.post(f"{OR_BASE}/chat/completions", headers=hdr, timeout=60, json={
            "model": model, "max_tokens": 1024,
            "messages": [{"role": "user", "content": [{"type": "text", "text": TRANSCRIBE_PROMPT},
                                                       {"type": "input_audio", "input_audio": audio}]}]})
        if not r.ok:
            raise HTTPException(502, f"Transcription failed ({r.status_code})")
        c = ((r.json().get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        if isinstance(c, list):
            c = "".join(x.get("text", "") for x in c if isinstance(x, dict))
        return {"text": c.strip()}
    except requests.RequestException:
        raise HTTPException(502, "Transcription service not reachable")


@app.get("/api/zones", dependencies=[Depends(require_login)])
def zones():
    """Run HR zones from intervals.icu (upper limits in bpm, 5 zones) for the zone chip on the run screen."""
    out = summarize_zones(_intervals_call(client().athlete), "Run")["sport_settings"]
    hz = (out[0].get("hr_zones") if out else None) or []
    return {"hr_zones": hz if len(hz) == 5 and all(isinstance(z, (int, float)) for z in hz) else None,
            "lthr": out[0].get("lthr") if out else None}


_MODEL_CACHE: dict = {}


def _hr_model(today: str):
    """HR->speed fit from recent runs, cached for 30 min (it needs several stream downloads)."""
    import time
    hit = _MODEL_CACHE.get(today)
    if hit and time.time() - hit[0] < 1800:
        return hit[1]
    m = _intervals_call(build_model, client(), today)
    _MODEL_CACHE[today] = (time.time(), m)
    return m


def _outdoor_item(item: dict, e: dict, desc: str, day: str) -> None:
    zs = summarize_zones(_intervals_call(client().athlete), "Run")["sport_settings"]
    hz = (zs[0].get("hr_zones") if zs else None) or []
    lthr = zs[0].get("lthr") if zs else None
    item["where"] = "outdoor"
    if len(hz) < 5:
        item["warnings"].append("no HR zones configured in intervals.icu for Run")
        return
    steps, warns = parse_outdoor(desc, hz, lthr)
    item["warnings"] += warns
    if not steps:
        return
    model = _hr_model(today_local())
    if not model:
        item["warnings"].append("not enough recent runs with heart rate to derive treadmill speeds")
        return
    w = to_treadmill(e.get("name") or "Outdoor workout", steps, model)
    w.where, w.date = "outdoor", item["date"]
    item["workout"] = w.to_dict()
    item["speed_model"] = {"activities": model["activities"], "samples": model["n"],
                           "hr_range": [round(x) for x in model["hr_range"]]}


@app.get("/api/planned", dependencies=[Depends(require_login)])
def planned(date: str | None = None):
    """Planned workouts of a day as kiekerun JSON. Only workouts with '... @ X% incline' steps
    (written by tcoach) can be converted; others are listed with workout=null."""
    day = date or today_local()
    try:
        datetime.strptime(day, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(422, "date must be YYYY-MM-DD")
    out = []
    events = _intervals_call(client().list_events, day, day)
    done = None  # (kind, m) of mat sessions already uploaded that day; fetched on the first mat entry

    def done_keys():
        keys = set()
        try:
            for a in client().list_activities(day, day):
                amk = matmod.parse_marker(a.get("description"))
                if amk:
                    keys.add((amk[0], amk[1].get("m") if amk[0] == "mobility" else amk[1].get("wo") if amk[0] == "me" else None))
        except Exception:
            pass
        return keys
    explicit_m = {mk2[1].get("m") for mk2 in (matmod.parse_marker(e.get("description")) for e in events)
                  if mk2 and mk2[0] == "mobility"}
    for e in events:
        item = {"event_id": e.get("id"), "name": e.get("name"), "date": (e.get("start_date_local") or "")[:10],
                "workout": None, "warnings": []}
        desc = e.get("description") or ""
        mk = matmod.parse_marker(desc)
        loose = None if mk else matmod.parse_loose_mobility(e.get("name"), desc)
        if mk or loose:
            # a hand-written entry naming several routines (M1 + M2) becomes one mat item per routine
            variants = [mk] if mk else [("mobility", {"m": m}) for m in matmod.loose_mobility_ms(e.get("name"), desc)
                                        if m not in explicit_m]  # a routine with its own entry is listed there
            for vi, (kind, kw) in enumerate(variants):
                it = dict(item, warnings=[])
                if vi:
                    it["event_id"] = None  # only the first routine pairs with the calendar entry
                key = (kind, kw.get("m") if kind == "mobility" else kw.get("wo") if kind == "me" else None)
                if done is None:
                    done = done_keys()
                it["done"] = key in done
                try:
                    it["where"], it["mat"] = "mat", matmod.build(kind, **kw)
                except ValueError as exc:
                    it["warnings"].append(str(exc))
                out.append(it)
            continue
        if "incline" not in desc and is_outdoor_text(desc):
            _outdoor_item(item, e, desc, day)
        elif "incline" not in desc:
            item["warnings"].append("no incline steps in description; not a treadmill workout")
        else:
            try:
                w, warns = parse_intervals_text(desc, name=e.get("name") or "Treadmill workout")
                w.date = item["date"]
                item["workout"], item["warnings"] = w.to_dict(), warns
            except ValueError as exc:
                item["warnings"].append(str(exc))
        out.append(item)
    return {"date": day, "items": out}


RUN_TYPES = ("Run", "VirtualRun", "TrailRun")


def _week_item(e: dict) -> dict:
    """One planned calendar entry for the week view, without building the workout (that happens on Start)."""
    desc, name = (e.get("description") or "").strip(), e.get("name") or "Workout"
    mk = matmod.parse_marker(desc)
    it = {"event_id": e.get("id"), "date": (e.get("start_date_local") or "")[:10], "name": name, "type": e.get("type"),
          "min": round(e["moving_time"] / 60) if e.get("moving_time") else None, "description": desc,
          "done": bool(e.get("paired_activity_id")), "treadmill": False}
    if mk or matmod.parse_loose_mobility(name, desc):
        it["where"] = "mat"
        it["kind"] = mk[0] if mk else "mobility"
    elif "incline" in desc:
        it["where"], it["treadmill"] = "treadmill", True
    elif e.get("type") in RUN_TYPES:
        it["where"], it["treadmill"] = "outdoor", bool(is_outdoor_text(desc))
    else:
        it["where"] = "watch"
    return it


def _parse_day(text: str) -> datetime:
    try:
        return datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(422, "date must be YYYY-MM-DD")


@app.get("/api/week", dependencies=[Depends(require_login)])
def week(date: str | None = None):
    """Monday to Sunday around a day: planned workouts with their status, plus activities that were not planned."""
    today = today_local()
    d = _parse_day(date or today)
    mon = d - timedelta(days=d.weekday())
    keys = [(mon + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(7)]
    cl = client()
    events = _intervals_call(cl.list_events, keys[0], keys[6])
    acts = _intervals_call(cl.list_activities, keys[0], min(keys[6], today)) if keys[0] <= today else []
    items = [_week_item(e) for e in events if (e.get("category") or "WORKOUT") == "WORKOUT"]
    ids, paired = {i["event_id"] for i in items}, {a.get("paired_event_id"): a for a in acts if a.get("paired_event_id")}
    for it in items:
        it["done"] = it["done"] or it["event_id"] in paired
    # a mat session logged without pairing still counts for the open entry of that day with the same content
    for a in acts:
        amk = matmod.parse_marker(a.get("description"))
        if amk and a.get("paired_event_id") not in ids:
            for it in items:
                mk = matmod.parse_marker(it["description"])
                if (not it["done"] and mk and mk[0] == amk[0] and it["date"] == (a.get("start_date_local") or "")[:10]
                        and all(mk[1].get(k) == amk[1].get(k) for k in ("wo", "m"))):
                    it["done"] = True
                    a["_matched"] = True
                    break
    days = [{"date": k, "items": [i for i in items if i["date"] == k]} for k in keys]
    rank = {"treadmill": 0, "outdoor": 0, "watch": 1, "mat": 2}
    for day in days:
        day["items"].sort(key=lambda i: (i["done"], rank[i["where"]], i.get("kind") == "mobility", i["event_id"] or 0))
        day["extra"] = [{"name": a.get("name") or a.get("type") or "Activity", "type": a.get("type"),
                         "min": round(a["moving_time"] / 60) if a.get("moving_time") else None,
                         "km": round(a["distance"] / 1000, 1) if a.get("distance") else None}
                        for a in acts if (a.get("start_date_local") or "")[:10] == day["date"]
                        and a.get("paired_event_id") not in ids and not a.get("_matched")]
    return {"today": today, "start": keys[0], "days": days, "total": len(items), "done": sum(i["done"] for i in items)}


class MoveIn(BaseModel):
    date: str


@app.post("/api/planned/{event_id}/move", dependencies=[Depends(require_login)])
def move_planned(event_id: int, body: MoveIn):
    """Put an open planned workout on another day (today up to 60 days ahead). Only the date changes."""
    to, today = _parse_day(body.date), _parse_day(today_local())
    if not today <= to <= today + timedelta(days=60):
        raise HTTPException(422, "a workout can be moved to today or up to 60 days ahead")
    cl = client()
    e = _intervals_call(cl.get_event, event_id)
    if (e.get("category") or "WORKOUT") != "WORKOUT":
        raise HTTPException(422, "only planned workouts can be moved")
    if e.get("paired_activity_id"):
        raise HTTPException(409, "this workout is already done")
    start = e.get("start_date_local") or ""
    old = _parse_day(start[:10])
    if old == to:
        return {"ok": True, "event_id": event_id, "from": body.date, "date": body.date}

    def shift(v: str) -> str:
        return (_parse_day(v[:10]) + (to - old)).strftime("%Y-%m-%d") + v[10:]
    fields = {"start_date_local": shift(start)}
    if e.get("end_date_local"):
        fields["end_date_local"] = shift(e["end_date_local"])
    res = _intervals_call(cl.update_event, event_id, fields) or {}
    lost = {k: e[k] for k in ("name", "description") if e.get(k) and res and res.get(k) != e[k]}
    if lost:  # never let a move change the workout itself
        _intervals_call(cl.update_event, event_id, {**fields, **lost})
    return {"ok": True, "event_id": event_id, "from": start[:10], "date": body.date}


class PlanIn(BaseModel):
    workout: dict
    date: str


@app.post("/api/planned", dependencies=[Depends(require_login)])
def plan(body: PlanIn):
    """Create or update one planned workout in the intervals.icu calendar."""
    try:
        w = Workout.from_dict(body.workout)
        datetime.strptime(body.date, "%Y-%m-%d")
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(422, str(exc))
    issues = validate(w)
    if has_errors(issues):
        raise HTTPException(422, "; ".join(str(i) for i in issues))
    res = _intervals_call(client().push_planned, [(w, body.date)])
    return {"ok": True, "event": res[0]}


PWA_DIR = ROOT / "server" / "pwa"


@app.get("/sw.js")
def service_worker():
    """Public on purpose (the browser fetches it without a page session); scope is the whole site."""
    return FileResponse(PWA_DIR / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(PWA_DIR / "manifest.webmanifest", media_type="application/manifest+json", headers={"Cache-Control": "max-age=3600"})


@app.get("/pwa/{name}")
def pwa_asset(name: str):
    f = PWA_DIR / name
    if name not in ("icon-192.png", "icon-512.png", "apple-touch-icon.png") or not f.exists():
        raise HTTPException(404)
    return FileResponse(f, media_type="image/png", headers={"Cache-Control": "max-age=86400"})


@app.get("/mat")
def mat_page(request: Request, c: HTTPBasicCredentials | None = Depends(basic)):
    gate = _page_gate(request, c)
    return gate or _with_session(request, FileResponse(ROOT / "mat.html", media_type="text/html", headers={"Cache-Control": "no-cache"}))


# ---------------------------------------------------------------- mat workouts (ME, Core 15)
@app.get("/api/mat/workout", dependencies=[Depends(require_login)])
def mat_workout(kind: str, wo: int | None = None, sets: int | None = None, rounds: int | None = None,
                hard: int = 0, vest: int | None = None, m: int | None = None):
    try:
        return matmod.build(kind, wo=wo, sets=sets, rounds=rounds, hard=bool(hard), vest=vest, m=m)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@app.get("/api/mat/progress", dependencies=[Depends(require_login)])
def mat_progress():
    return matmod.progress(client(), today_local())


class MatUploadIn(BaseModel):
    kind: str
    wo: int | None = None
    sets: int | None = None
    rounds: int | None = None
    hard: bool = False
    vest: int | None = None
    m: int | None = None
    started_at: str
    duration_s: int
    feedback: dict | None = None
    paired_event_id: int | None = None


@app.post("/api/mat/upload", dependencies=[Depends(require_login)])
def mat_upload(body: MatUploadIn):
    """Finished mat session -> a file-less WeightTraining activity (pairs with the planned entry)."""
    try:
        w = matmod.build(body.kind, wo=body.wo, sets=body.sets, rounds=body.rounds, hard=body.hard, vest=body.vest, m=body.m)
        start = datetime.fromisoformat(body.started_at.replace("Z", "+00:00"))
        fb = parse_feedback(body.feedback)
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc))
    if not 60 <= body.duration_s <= 4 * 3600:
        raise HTTPException(422, "duration_s must be 60 s - 4 h")
    local = start.astimezone(ZoneInfo(os.environ.get("TZ_NAME", "Europe/Berlin")))
    kw = {k: v for k, v in (("wo", body.wo), ("sets", body.sets), ("rounds", body.rounds), ("vest", body.vest), ("m", body.m)) if v is not None}
    if body.hard:
        kw["hard"] = True
    desc = matmod.marker(body.kind, **kw) + "\n" + matmod.overview(w)
    if fb.note:
        desc += "\n\n" + fb.note
    ev = {"start_date_local": local.strftime("%Y-%m-%dT%H:%M:%S"), "type": "WeightTraining", "name": w["name"],
          "description": desc, "moving_time": body.duration_s, "elapsed_time": body.duration_s,
          "external_id": "kiekerun-mat-" + run_id(start)}
    cl = client()
    try:  # a retry after a lost response must not create the workout twice
        day = local.strftime("%Y-%m-%d")
        for a in cl.list_activities(day, day):
            if a.get("external_id") == ev["external_id"]:
                return {"ok": True, "id": a.get("id"), "updated": [], "update_error": None, "duplicate": True}
    except Exception:
        pass
    pid = body.paired_event_id
    if not pid:  # page did not pass one: pair with an open planned entry of the same day and kind
        try:
            day = local.strftime("%Y-%m-%d")
            for e in cl.list_events(day, day):
                if e.get("paired_activity_id") or e.get("activity_id"):
                    continue  # already done
                d = e.get("description") or ""
                mk = matmod.parse_marker(d) or matmod.parse_loose_mobility(e.get("name"), d)
                if mk and mk[0] == body.kind:
                    pid = e.get("id")
                    break
        except Exception:
            pid = None
    if pid:
        ev["paired_event_id"] = pid
    res = _intervals_call(cl.create_manual_activity, ev)
    aid = res.get("id") if isinstance(res, dict) else None
    fields = {k: v for k, v in (("icu_rpe", fb.rpe), ("feel", fb.feel)) if v}
    update_error = None
    if aid and fields:
        try:
            cl.update_activity(aid, fields)
        except IntervalsError as exc:
            update_error = str(exc)
    return {"ok": True, "id": aid, "updated": sorted(fields), "update_error": update_error}


@app.get("/api/mat/img/{name}", dependencies=[Depends(require_login)])
def mat_img(name: str):
    """Exercise graphics: <key>.png (or jpg/webp/svg/gif) from $KIEKERUN_IMG_DIR (default /data/img) first,
    then the bundled stick figures in ./img."""
    if not re.fullmatch(r"[a-z0-9-]{1,60}", name):
        raise HTTPException(404, "no image")
    for base in (Path(os.environ.get("KIEKERUN_IMG_DIR", "/data/img")), ROOT / "img"):
        for ext in ("png", "jpg", "jpeg", "webp", "svg", "gif"):
            f = base / f"{name}.{ext}"
            if f.is_file():
                return FileResponse(f, headers={"Cache-Control": "max-age=3600"})
    raise HTTPException(404, "no image")


_RUNS: dict[str, RunStore | None] = {}


def runs() -> RunStore | None:
    """The run archive, or None if its file cannot be created. One store per configured path."""
    path = os.environ.get("KIEKERUN_DB", "/data/kiekerun.db")
    if path not in _RUNS:
        _RUNS[path] = RunStore.from_env()
    return _RUNS[path]


class RunIn(BaseModel):
    log: dict
    status: str = "recording"


def _parse_start(log: dict) -> datetime:
    try:
        start = datetime.fromisoformat(str(log["started_at"]).replace("Z", "+00:00"))
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(422, f"bad log: started_at ({exc})")
    return start if start.tzinfo else start.replace(tzinfo=timezone.utc)


@app.get("/api/runs", dependencies=[Depends(require_login)])
def runs_list(limit: int = 30):
    st = runs()
    if st is None:
        return {"enabled": False, "runs": []}
    return {"enabled": True, "persistent": st.persistent, "runs": st.list(max(1, min(limit, 100)))}


@app.post("/api/runs", dependencies=[Depends(require_login)])
def runs_save(body: RunIn):
    """Autosave / final save of a run log from the page (status recording or finished)."""
    st = runs()
    if st is None:
        raise HTTPException(503, "run archive unavailable")
    if body.status not in ("recording", "finished"):
        raise HTTPException(422, "status must be recording or finished")
    if not isinstance(body.log.get("events"), list) or not isinstance(body.log.get("hr", []), list):
        raise HTTPException(422, "bad log: events/hr")
    rid = run_id(_parse_start(body.log))
    try:
        return {"id": rid, "status": st.save(rid, body.log, body.status)}
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@app.get("/api/runs/{rid}", dependencies=[Depends(require_login)])
def runs_get(rid: str):
    st = runs()
    r = st.get(rid) if st and ID_RE.match(rid) else None
    if r is None:
        raise HTTPException(404, "run not found")
    return r


@app.delete("/api/runs/{rid}", dependencies=[Depends(require_login)])
def runs_delete(rid: str):
    st = runs()
    if not (st and ID_RE.match(rid) and st.delete(rid)):
        raise HTTPException(404, "run not found")
    return {"ok": True}


class UploadIn(BaseModel):
    log: dict
    paired_event_id: int | None = None


def body_weight_kg(cl: IntervalsClient) -> float | None:
    """Weight for the calorie estimate: intervals.icu profile first, BODY_WEIGHT_KG as fallback."""
    try:
        w = cl.athlete().get("icu_weight")
    except IntervalsError:
        w = None
    if not isinstance(w, (int, float)) or not 30 < w < 250:
        try:
            w = float(os.environ.get("BODY_WEIGHT_KG", ""))
        except ValueError:
            return None
    return float(w) if 30 < w < 250 else None


@app.post("/api/upload", dependencies=[Depends(require_login)])
def upload(body: UploadIn):
    """Runner log -> FIT with elevation, HR and calorie estimate -> intervals.icu activity,
    then RPE / feel / carbs / description (note + vertical speed per block) on the activity."""
    log = body.log
    try:
        samples = samples_from_log(log)
        start = datetime.fromisoformat(str(log["started_at"]).replace("Z", "+00:00"))
        fb = parse_feedback(log.get("feedback"))
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(422, f"bad log: {exc}")
    blocks = log.get("blocks") if isinstance(log.get("blocks"), list) else []
    try:
        stats = block_stats(samples, blocks)
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(422, f"bad blocks: {exc}")

    cl = client()
    weight = body_weight_kg(cl)
    kcal = estimate_kcal(samples, weight) if weight else None
    description = build_description(fb, stats, len(samples), kcal, body.log.get("conn") if isinstance(body.log.get("conn"), list) else None)

    ext_id = run_id(start)
    with tempfile.TemporaryDirectory() as tmp:
        fit = Path(tmp) / "kiekerun.fit"
        tot = write_fit(samples, fit, start=start, calories=kcal)
        res = _intervals_call(
            cl.upload_activity, fit, name=log.get("name"),
            external_id=ext_id, paired_event_id=body.paired_event_id, device_name="KiekeRun")

    fields = {}
    if fb.rpe:
        fields["icu_rpe"] = fb.rpe
    if fb.feel:
        fields["feel"] = fb.feel
    if fb.carbs_total:
        fields["carbs_ingested"] = fb.carbs_total
    if description:
        fields["description"] = description
    acts = (res or {}).get("activities") or []
    update_error = None
    if acts and fields:  # no id = intervals.icu saw a duplicate file; nothing to update
        try:
            cl.update_activity(acts[0]["id"], fields)
        except IntervalsError as exc:  # the upload itself succeeded, so report instead of failing
            update_error = str(exc)
    store_error = None
    st = runs()
    if st is not None:  # archive the run as uploaded; a database problem never fails the upload
        try:
            st.save(ext_id, log, "uploaded", acts[0]["id"] if acts else None)
        except Exception as exc:  # noqa: BLE001 - sqlite and value errors alike
            store_error = str(exc)
    return {"ok": True, "totals": tot, "calories": kcal, "updated": sorted(fields), "update_error": update_error,
            "intervals": res, "store_error": store_error}


# ---------------------------------------------------------------- coach connector (MCP, read-only)
def mcp_write_enabled() -> bool:
    return os.environ.get("MCP_ALLOW_WRITE", "").strip().lower() in ("1", "true", "yes")


@app.api_route("/mcp/{token}", methods=["GET", "POST", "DELETE"])
async def mcp_endpoint(token: str, request: Request):
    """Streamable-HTTP MCP endpoint for claude.ai. The URL itself is the secret (MCP_TOKEN);
    wrong token or unset MCP_TOKEN look like a missing route."""
    ip = client_ip(request)
    wait = FAILS.retry_after(ip)
    if wait:
        raise _too_many(wait)
    expected = os.environ.get("MCP_TOKEN", "")
    if len(expected) < 16 or not secrets.compare_digest(token.encode(), expected.encode()):
        FAILS.fail(ip)  # scanners guessing the path lock themselves out
        raise HTTPException(404, "not found")
    wait = MCP_RATE.hit(ip)
    if wait:
        raise _too_many(wait)
    if request.method != "POST":  # no server-initiated stream, no sessions
        return Response(status_code=405, headers={"Allow": "POST"})
    try:
        body = await request.json()
    except ValueError:
        return JSONResponse(mcpmod._err(None, -32700, "parse error"), status_code=400)
    if isinstance(body, list):
        out = [r for r in (mcpmod.handle(m, client, today_local, mcp_write_enabled()) for m in body) if r is not None]
        return JSONResponse(out) if out else Response(status_code=202)
    out = mcpmod.handle(body, client, today_local, mcp_write_enabled())
    return JSONResponse(out) if out is not None else Response(status_code=202)
