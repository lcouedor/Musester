import logging
import secrets
import threading
import time
from functools import wraps
from urllib.parse import quote

from flask import Blueprint, request, jsonify, redirect, session

import config
from daily import generate as gen
from daily.questions import build_questions
from db import fetchall, fetchone, execute
from engine.compose import explain_track, CATEGORY_FR
from engine.data import load_catalog
from engine.params import merged, DEFAULTS
from engine.vocab import (CONTEXTS, VIBES, UNIVERSES, STATUSES, FAMILY_LIST, MOODS, TEMPOS,
                          VOCALS, TEXTURES, FAMILIES, FAMILY_FR, STATUS_ORDER, STATUS_FR, CONTEXT_MERGE)
from ingest import prep
from services import jobs
from services.auth import (get_auth_url, exchange_code, save_token, get_valid_token, missing_scopes,
                           create_session_token, get_user_id_by_session_token, clear_session_token)
from services.spotify import Spotify
from util import jloads, jdumps, now_iso, state_get, settings_get, settings_set, local_today, norm

logger = logging.getLogger(__name__)
bp = Blueprint("api", __name__)


def ok(data):
    return jsonify({"error": None, "data": data})


def err(msg, status=400):
    return jsonify({"error": msg, "data": None}), status


def _user():
    h = request.headers.get("Authorization", "")
    return get_user_id_by_session_token(h[7:].strip()) if h.startswith("Bearer ") else None


def auth(f):
    @wraps(f)
    def wrapper(*a, **kw):
        uid = _user()
        if not uid:
            return err("Not authenticated", 401)
        try:
            get_valid_token(uid)
        except Exception:
            clear_session_token(uid)
            return err("Spotify session expired", 401)
        return f(uid, *a, **kw)
    return wrapper


def _day():
    d = request.args.get("day") or (request.get_json(silent=True) or {}).get("day")
    if d and len(d) == 10:
        return d
    return local_today(config.TIMEZONE)


# ------------------------------------------------------------------ auth
@bp.route("/auth/login")
def login():
    state = secrets.token_urlsafe(16)
    session["oauth_state"] = state
    return redirect(get_auth_url(state))


@bp.route("/auth/callback")
def callback():
    if request.args.get("error"):
        return redirect(f"{config.FRONTEND_URL}?error={quote(request.args['error'])}")
    if request.args.get("state") != session.get("oauth_state"):
        return err("Invalid state parameter", 403)
    try:
        token = exchange_code(request.args.get("code"))
        user_id = Spotify(token["access_token"]).me()["id"]
        save_token(user_id, token)
    except Exception:
        logger.exception("Spotify auth failed")
        return redirect(f"{config.FRONTEND_URL}?error=auth_failed")
    return redirect(f"{config.FRONTEND_URL}#token={create_session_token(user_id)}")


@bp.route("/auth/logout")
def logout():
    uid = _user()
    if uid:
        clear_session_token(uid)
    return ok({"message": "Logged out"})


@bp.route("/auth/me")
def me():
    uid = _user()
    if not uid:
        return err("Not authenticated", 401)
    return ok({"user_id": uid, "missing_scopes": missing_scopes(uid)})


# ---------------------------------------------------------------- status
@bp.route("/api/status")
@auth
def status(uid):
    day = _day()
    counts = prep.library_counts(uid)
    gen_row = fetchone("""SELECT id, status, mode, summary, created_at, attempt FROM generations
                          WHERE user_id = ? AND day = ? ORDER BY created_at DESC LIMIT 1""", (uid, day))
    return ok({
        "day": day,
        "counts": counts,
        "last_prep": state_get(uid, "last_prep"),
        "prep_job": jobs.running("prep", uid),
        "gen_job": jobs.running("generate", uid),
        "generation": {**gen_row, "summary": jloads(gen_row["summary"])} if gen_row else None,
        "missing_scopes": missing_scopes(uid),
        "vocab": {"contexts": {k: v["desc"] for k, v in CONTEXTS.items()}, "vibes": VIBES,
                  "universes": UNIVERSES, "statuses": STATUSES, "categories": CATEGORY_FR},
    })


@bp.route("/api/prep", methods=["POST"])
@auth
def start_prep(uid):
    force = bool((request.get_json(silent=True) or {}).get("force"))
    return ok({"job_id": jobs.start("prep", uid, prep.run, uid, force)})


@bp.route("/api/jobs/<job_id>")
@auth
def job_status(uid, job_id):
    j = jobs.get(job_id)
    return ok(j) if j else err("Job introuvable", 404)


@bp.route("/api/jobs/<job_id>", methods=["DELETE"])
@auth
def job_cancel(uid, job_id):
    jobs.cancel(job_id)
    return ok({"cancelled": True})


# ----------------------------------------------------------------- daily
@bp.route("/api/today")
@auth
def today(uid):
    day = _day()
    hour = int(request.args.get("hour", 9))
    return ok(build_questions(uid, day, hour))


@bp.route("/api/generate", methods=["POST"])
@auth
def generate(uid):
    body = request.get_json(silent=True) or {}
    day = _day()
    mode = body.get("mode", "guided")
    answers = body.get("answers") or {}
    ctx = body.get("context")
    if ctx and ctx not in CONTEXTS:
        return err("Contexte inconnu")
    job_id = jobs.start("generate", uid, gen.run, uid, day, mode, answers, ctx)
    return ok({"job_id": job_id})


@bp.route("/api/playlists")
@auth
def playlists(uid):
    day = request.args.get("day")
    if day:
        rows = fetchall("""SELECT * FROM managed_playlists WHERE user_id = ? AND day = ? AND status = 'active'
                           ORDER BY created_at""", (uid, day))
    else:
        rows = fetchall("""SELECT * FROM managed_playlists WHERE user_id = ? ORDER BY day DESC, created_at
                           LIMIT 80""", (uid,))
    detail = request.args.get("detail") == "1"
    ids = set()
    for r in rows:
        tl = jloads(r["track_ids"], [])
        ids.update(tl if detail else tl[:8])
    meta = _track_meta(list(ids))
    out = []
    for r in rows:
        ex = jloads(r["explain"], {}) or {}
        item = {k: r[k] for k in ("spotify_id", "day", "context", "name", "status", "duration_ms", "regen_count",
                                  "created_at", "updated_at", "sync_status")}
        item.update({"mix": ex.get("mix"), "theme": ex.get("theme"), "warnings": ex.get("warnings"),
                     "musts": ex.get("musts"), "count": len(jloads(r["track_ids"], [])),
                     "theme_label": FAMILY_FR.get(ex.get("theme"), ""),
                     "covers": _covers(jloads(r["track_ids"], []), meta)})
        if detail:
            item["tracks"] = [{**meta.get(t, {"id": t}), **(ex.get("explain", {}).get(t, {}))}
                              for t in jloads(r["track_ids"], [])]
            item["targets"] = ex.get("targets")
            item["pool_size"] = ex.get("pool_size")
        out.append(item)
    return ok(out)


def _covers(tids, meta, n=4):
    out = []
    for t in tids:
        c = (meta.get(t) or {}).get("cover")
        if c and c not in out:
            out.append(c)
        if len(out) == n:
            break
    return out


def _track_meta(ids: list) -> dict:
    out = {}
    for i in range(0, len(ids), 400):
        chunk = ids[i:i + 400]
        ph = ",".join("?" * len(chunk))
        for r in fetchall(f"""SELECT t.id, t.name, t.artist_names, t.album_name, t.cover_url, t.duration_ms,
                                     a.data AS ai FROM tracks t LEFT JOIN track_ai a ON a.track_id = t.id
                              WHERE t.id IN ({ph})""", chunk):
            ai = jloads(r["ai"], {}) or {}
            out[r["id"]] = {"id": r["id"], "name": r["name"], "artists": jloads(r["artist_names"], []),
                            "album": r["album_name"], "cover": r["cover_url"], "duration_ms": r["duration_ms"],
                            "family": ai.get("family"), "subgenre": ai.get("subgenre"),
                            "energy": ai.get("energy")}
    return out


@bp.route("/api/history")
@auth
def history(uid):
    rows = fetchall("""SELECT id, day, mode, status, attempt, created_at, summary, answers FROM generations
                       WHERE user_id = ? ORDER BY created_at DESC LIMIT 40""", (uid,))
    for r in rows:
        r["summary"] = jloads(r["summary"])
        r["answers"] = jloads(r["answers"])
    # Écoutes effectives des propositions (signal « proposé » ≠ « écouté »)
    stats = fetchone("""SELECT COUNT(*) AS proposed,
                        SUM(CASE WHEN EXISTS (SELECT 1 FROM plays x WHERE x.user_id = p.user_id
                            AND x.track_id = p.track_id AND x.played_at >= p.proposed_at) THEN 1 ELSE 0 END) AS heard
                        FROM proposals p WHERE p.user_id = ?""", (uid,))
    adopted = fetchone("SELECT COUNT(*) AS n FROM discovery WHERE user_id = ? AND status = 'adopted'", (uid,))
    return ok({"generations": rows, "proposals": stats, "adopted": adopted["n"]})


# --------------------------------------------------------------- library
@bp.route("/api/search")
@auth
def search(uid):
    qv = norm(request.args.get("q", ""))
    kind = request.args.get("kind", "track")
    if len(qv) < 2:
        return ok([])
    prios = {(r["scope"], r["item_id"]): r["status"] for r in
             fetchall("SELECT scope, item_id, status FROM priorities WHERE user_id = ?", (uid,))}
    if kind == "artist":
        rows = fetchall("SELECT id, name, genres, image_url FROM artists")
        res = [r for r in rows if qv in norm(r["name"])][:30]
        return ok([{"id": r["id"], "name": r["name"], "genres": jloads(r["genres"], []),
                    "image": r["image_url"], "status": prios.get(("artist", r["id"]), "normal")} for r in res])
    if kind == "album":
        rows = fetchall("""SELECT DISTINCT t.album_id AS id, t.album_name AS name, t.artist_names, t.cover_url
                           FROM library l JOIN tracks t ON t.id = l.track_id WHERE l.user_id = ?""", (uid,))
        res = [r for r in rows if r["name"] and qv in norm(r["name"] + " " + " ".join(jloads(r["artist_names"], [])))][:30]
        return ok([{"id": r["id"], "name": r["name"], "artists": jloads(r["artist_names"], []), "cover": r["cover_url"],
                    "status": prios.get(("album", r["id"]), "normal")} for r in res])
    rows = fetchall("""SELECT t.id, t.name, t.artist_names, t.album_name, t.cover_url,
                              CASE WHEN l.track_id IS NULL THEN 0 ELSE 1 END AS liked
                       FROM tracks t LEFT JOIN library l ON l.track_id = t.id AND l.user_id = ? AND l.removed_at IS NULL
                       WHERE l.track_id IS NOT NULL
                          OR t.id IN (SELECT track_id FROM discovery WHERE user_id = ?)""", (uid, uid))
    res = [r for r in rows if qv in norm(r["name"] + " " + " ".join(jloads(r["artist_names"], [])))][:40]
    return ok([{"id": r["id"], "name": r["name"], "artists": jloads(r["artist_names"], []), "album": r["album_name"],
                "cover": r["cover_url"], "liked": bool(r["liked"]),
                "status": prios.get(("track", r["id"]), "normal")} for r in res])


@bp.route("/api/track/<tid>")
@auth
def track_detail(uid, tid):
    params = merged(settings_get(uid).get("engine"))
    catalog = load_catalog(uid, params, with_meta=True)
    t = catalog["tracks"].get(tid)
    base = _track_meta([tid]).get(tid)
    if not base:
        return err("Morceau inconnu", 404)
    enr = fetchone("SELECT * FROM track_enrich WHERE track_id = ?", (tid,)) or {}
    plays = fetchall("SELECT played_at FROM plays WHERE user_id = ? AND track_id = ? ORDER BY played_at DESC LIMIT 200",
                     (uid, tid))
    props = fetchall("""SELECT p.day, m.name FROM proposals p LEFT JOIN managed_playlists m ON m.spotify_id = p.playlist_id
                        WHERE p.user_id = ? AND p.track_id = ? ORDER BY p.proposed_at DESC LIMIT 20""", (uid, tid))
    out = {**base, "enrich": {k: enr.get(k) for k in ("bpm", "rank", "gain", "language", "instrumental", "genres")},
           "plays": [p["played_at"] for p in plays], "proposals": props}
    if t:
        out["liked"] = t["liked"]
        out["added_at"] = t["added_at"]
        out["discovery"] = t.get("disc")
        out["artist_ids"] = t["artist_ids"]
        out["album_id"] = t["album_id"]
        out["features"] = catalog["meta"].get(tid)
        ex = explain_track(t, catalog, params)
        out["priority"] = {"status": ex["priority"][0], "scope": ex["priority"][1]}
        out["why"] = ex.get("why") or []
        out["blocked"] = ex.get("blocked")
        # « Convient pour » : contextes compatibles (corrigeables à la main)
        out["contexts"] = [{"id": c, "label": CONTEXTS[c]["desc"], "on": r["status"] == "compatible",
                            "human": ("ctx:" + c) in (out["features"] or {})}
                           for c, r in ex["contexts"].items() if c not in CONTEXT_MERGE]
        out["family_label"] = FAMILY_FR.get((t.get("f") or {}).get("family"), "")
        pr = catalog["priorities"]
        out["statuses"] = {"track": pr.get(("track", tid), "normal"),
                           "album": pr.get(("album", t.get("album_id")), "normal"),
                           "artist": pr.get(("artist", (t.get("artist_ids") or [None])[0]), "normal")}
    return ok(out)


@bp.route("/api/track/<tid>/feature", methods=["PUT", "DELETE"])
@auth
def track_feature(uid, tid):
    body = request.get_json(silent=True) or {}
    feature = body.get("feature")
    if not feature:
        return err("feature manquante")
    if request.method == "DELETE":
        execute("DELETE FROM feature_overrides WHERE user_id = ? AND track_id = ? AND feature = ?", (uid, tid, feature))
        return ok({"deleted": True})
    p = merged(settings_get(uid).get("engine"))["confidence"]
    source = "consolidated" if body.get("confirm") else "human"
    execute("""INSERT INTO feature_overrides (user_id, track_id, feature, value, source, confidence, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (user_id, track_id, feature) DO UPDATE SET value = excluded.value,
               source = excluded.source, confidence = excluded.confidence, updated_at = excluded.updated_at""",
            (uid, tid, feature, jdumps(body.get("value")), source, p[source], now_iso()))
    return ok({"saved": True})


@bp.route("/api/priority", methods=["PUT"])
@auth
def set_priority(uid):
    b = request.get_json(silent=True) or {}
    if b.get("scope") not in ("artist", "album", "track") or b.get("status") not in STATUSES or not b.get("item_id"):
        return err("Paramètres invalides")
    if b["status"] == "normal":
        execute("DELETE FROM priorities WHERE user_id = ? AND scope = ? AND item_id = ?", (uid, b["scope"], b["item_id"]))
    else:
        execute("""INSERT INTO priorities (user_id, scope, item_id, status, label, updated_at) VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT (user_id, scope, item_id) DO UPDATE SET status = excluded.status,
                   label = COALESCE(excluded.label, priorities.label), updated_at = excluded.updated_at""",
                (uid, b["scope"], b["item_id"], b["status"], b.get("label"), now_iso()))
    return ok({"saved": True})


@bp.route("/api/priorities")
@auth
def list_priorities(uid):
    rows = fetchall("SELECT scope, item_id, status, label, updated_at FROM priorities WHERE user_id = ? "
                    "ORDER BY updated_at DESC", (uid,))
    ids = {sc: [r["item_id"] for r in rows if r["scope"] == sc] for sc in ("track", "album", "artist")}
    info = {}
    if ids["track"]:
        for tid, m in _track_meta(ids["track"]).items():
            info[("track", tid)] = {"name": m["name"], "sub": ", ".join(m["artists"]), "cover": m["cover"]}
    if ids["album"]:
        ph = ",".join("?" * len(ids["album"]))
        for r in fetchall(f"SELECT album_id, album_name, artist_names, cover_url FROM tracks WHERE album_id IN ({ph})",
                          ids["album"]):
            info.setdefault(("album", r["album_id"]), {"name": r["album_name"],
                                                       "sub": ", ".join(jloads(r["artist_names"], [])[:2]),
                                                       "cover": r["cover_url"]})
    if ids["artist"]:
        ph = ",".join("?" * len(ids["artist"]))
        for r in fetchall(f"SELECT id, name, image_url, genres FROM artists WHERE id IN ({ph})", ids["artist"]):
            info[("artist", r["id"])] = {"name": r["name"], "sub": ", ".join(jloads(r["genres"], [])[:2]),
                                         "cover": r["image_url"]}
    out = []
    for r in rows:
        i = info.get((r["scope"], r["item_id"]), {})
        out.append({**r, "name": i.get("name") or r["label"] or r["item_id"], "sub": i.get("sub") or "",
                    "cover": i.get("cover")})
    return ok(out)


@bp.route("/api/waves")
@auth
def waves(uid):
    params = merged(settings_get(uid).get("engine"))
    catalog = load_catalog(uid, params)
    meta = _track_meta([t for w in catalog["waves"][:12] for t in w["tracks"][:8]])
    out = []
    for w in catalog["waves"][:40]:
        out.append({k: w[k] for k in ("id", "start", "end", "size", "age_days", "weight")} |
                   {"sample": [meta[t] for t in w["tracks"][:8] if t in meta]})
    return ok(out)


@bp.route("/api/discovery")
@auth
def discovery_pool(uid):
    rows = fetchall("""SELECT d.track_id, d.source, d.reason, d.status, d.added_at, d.quality FROM discovery d
                       WHERE d.user_id = ? ORDER BY d.added_at DESC LIMIT 150""", (uid,))
    meta = _track_meta([r["track_id"] for r in rows])
    counts = fetchall("SELECT source, status, COUNT(*) AS n FROM discovery WHERE user_id = ? GROUP BY source, status",
                      (uid,))
    return ok({"items": [{**r, **meta.get(r["track_id"], {})} for r in rows], "counts": counts})


@bp.route("/api/discovery/<tid>", methods=["DELETE"])
@auth
def discovery_reject(uid, tid):
    execute("UPDATE discovery SET status = 'rejected', status_at = ? WHERE user_id = ? AND track_id = ?",
            (now_iso(), uid, tid))
    return ok({"rejected": True})


@bp.route("/api/settings", methods=["GET", "PUT"])
@auth
def settings(uid):
    if request.method == "PUT":
        b = request.get_json(silent=True) or {}
        settings_set(uid, "engine", b.get("engine") or {})
    s = settings_get(uid)
    return ok({"overrides": s.get("engine") or {}, "effective": merged(s.get("engine")), "defaults": DEFAULTS})


@bp.route("/api/vocab")
def vocab():
    return ok({"families": FAMILY_LIST, "moods": MOODS, "tempos": TEMPOS, "vocals": VOCALS, "textures": TEXTURES,
               "contexts": {k: v["desc"] for k, v in CONTEXTS.items()}, "statuses": STATUSES,
               "status_order": STATUS_ORDER, "status_fr": STATUS_FR, "family_fr": FAMILY_FR,
               "universes": UNIVERSES, "family_universe": FAMILIES})


# ------------------------------------------------------------------ cron
_last_collect = [0.0]


@bp.route("/api/cron/collect", methods=["GET", "POST"])
def cron_collect():
    """Collecte périodique des écoutes (Recently Played ne garde que 50
    titres). Sans effet de bord risqué, limité à un passage / 10 min."""
    if time.time() - _last_collect[0] < 600:
        return ok({"skipped": True})
    res = prep.collect_all()
    _last_collect[0] = time.time()
    return ok(res)


@bp.route("/api/cron/probe")
def cron_probe():
    """Latence des services externes vus depuis le serveur (diagnostic)."""
    from services import deezer
    from services.lyrics import get_lyrics
    out = {}
    t = time.time(); d = deezer.track_by_isrc("USRE11000577"); out["deezer_s"] = round(time.time() - t, 2); out["deezer_ok"] = bool(d)
    t = time.time(); l = get_lyrics("Arctic Monkeys", "505"); out["lrclib_s"] = round(time.time() - t, 2); out["lrclib_ok"] = l["found"]
    out["deezer_stats"] = dict(deezer.stats)
    out["deezer_available"] = deezer.available()
    out["running_threads"] = [th.name for th in threading.enumerate() if th.name.startswith("job-")]
    return ok(out)
