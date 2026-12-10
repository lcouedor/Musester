import hmac
import logging
import os
import secrets
import threading
import time
from functools import wraps
from urllib.parse import quote

from flask import Blueprint, request, jsonify, redirect, session

import config
from daily import generate as gen
from daily.questions import build_questions
from daily import rules as rules_mod, from_track, edit as edit_mod
from db import fetchall, fetchone, execute
from engine.compose import explain_track, CATEGORY_FR
from engine.data import load_catalog, cached_catalog, refresh_track, invalidate
from engine.params import merged, DEFAULTS
from engine.vocab import (CONTEXTS, BASE_CONTEXTS, VIBES, UNIVERSES, STATUSES, FAMILY_LIST, MOODS, TEMPOS,
                          VOCALS, TEXTURES, FAMILIES, FAMILY_FR, STATUS_ORDER, STATUS_FR, CONTEXT_MERGE, is_sound)
from ingest import prep, discovery as disc_mod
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
def _fresh_summary(uid, day, summary):
    """Retire des « incontournables non placés » ceux qui sont bien dans une
    playlist du jour (sélection normale, régénération d'une playlist…)."""
    um = (summary or {}).get("unplaced_musts") or []
    if not um:
        return summary
    rows = fetchall("""SELECT t.id, t.album_id, t.artist_ids FROM proposals p JOIN tracks t ON t.id = p.track_id
                       WHERE p.user_id = ? AND p.day = ?""", (uid, day))
    ids = {r["id"] for r in rows}
    albums = {r["album_id"] for r in rows}
    artists = {a for r in rows for a in (jloads(r["artist_ids"], []) or [])}
    have = {"track": ids, "album": albums, "artist": artists}
    summary["unplaced_musts"] = [u for u in um if u.get("id") not in have.get(u.get("scope"), set())]
    return summary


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
        "generation": {**gen_row, "summary": _fresh_summary(uid, day, jloads(gen_row["summary"]))} if gen_row else None,
        "missing_scopes": missing_scopes(uid),
        "vocab": {"contexts": {k: v["desc"] for k, v in BASE_CONTEXTS.items()}, "vibes": VIBES,
                  "universes": UNIVERSES, "statuses": STATUSES, "categories": CATEGORY_FR},
    })


@bp.route("/api/prep", methods=["POST"])
@auth
def start_prep(uid):
    force = bool((request.get_json(silent=True) or {}).get("force"))
    return ok({"job_id": jobs.start("prep", uid, prep.run, uid, force)})


@bp.route("/api/collect", methods=["POST"])
@auth
def collect_recent(uid):
    try:
        out = prep.collect_recent(uid)
        # Playlists supprimées dans Spotify : retirées tout de suite
        from daily import gone
        try:
            out["gone"] = gone.check(uid, force=True)
        except Exception as e:
            logger.warning("gone check: %s", e)
        return ok(out)
    except Exception as e:
        logger.warning("collect_recent failed: %s", e)
        return err("Spotify injoignable pour l'instant, réessaie dans un instant", 502)


@bp.route("/api/stats")
@auth
def stats_route(uid):
    """Statistiques d'écoute et découvertes grâce à Musester (5.31)."""
    from daily import stats
    days = request.args.get("days", 30, type=int)
    return ok(stats.compute(uid, days if days in (30, 180, 365) else 30))


# ------------------------------------------------------------------ radio
@bp.route("/api/radio", methods=["GET"])
@auth
def radio_state(uid):
    from daily import radio
    return ok(radio.public(uid))


@bp.route("/api/radio/start", methods=["POST"])
@auth
def radio_start(uid):
    from daily import radio
    b = request.get_json(silent=True) or {}
    try:
        return ok(radio.start(uid, None, b.get("seed"), mix=b.get("mix") or "mix", settings=b.get("settings"),
                              text=b.get("text") or ""))
    except radio.RadioError as e:
        return err(str(e), 409)


@bp.route("/api/radio/text", methods=["POST"])
@auth
def radio_text(uid):
    from daily import radio
    try:
        return ok(radio.set_text(uid, (request.get_json(silent=True) or {}).get("text") or ""))
    except radio.RadioError as e:
        return err(str(e), 409)


@bp.route("/api/radio/settings", methods=["POST"])
@auth
def radio_settings(uid):
    from daily import radio
    try:
        return ok(radio.update_settings(uid, request.get_json(silent=True) or {}))
    except radio.RadioError as e:
        return err(str(e), 409)


@bp.route("/api/radio/tick", methods=["POST"])
@auth
def radio_tick(uid):
    from daily import radio
    return ok(radio.tick(uid))


@bp.route("/api/radio/stop", methods=["POST"])
@auth
def radio_stop(uid):
    from daily import radio
    return ok(radio.stop(uid))


@bp.route("/api/jobs/<job_id>")
@auth
def job_status(uid, job_id):
    j = jobs.get(job_id)
    if not j or j.get("user_id") not in (None, uid):
        return err("Job introuvable", 404)
    return ok({k: v for k, v in j.items() if k != "user_id"})


@bp.route("/api/jobs/<job_id>", methods=["DELETE"])
@auth
def job_cancel(uid, job_id):
    j = jobs.get(job_id)
    if not j or j.get("user_id") not in (None, uid):
        return err("Job introuvable", 404)
    jobs.cancel(job_id)
    return ok({"cancelled": True})


_BG, _BG_LOCK = {}, threading.Lock()


def _in_background(key: str, fn, every: float = 30):
    """Lance fn() dans un fil à part, au plus une fois toutes les `every`
    secondes et jamais deux à la fois : l'écran n'attend pas (5.50)."""
    now = time.monotonic()
    with _BG_LOCK:
        last, running = _BG.get(key, (0, False))
        if running or now - last < every:
            return
        _BG[key] = (now, True)

    def go():
        try:
            fn()
        except Exception as e:
            logging.getLogger("app").warning("%s: %s", key, e)
        finally:
            with _BG_LOCK:
                _BG[key] = (_BG[key][0], False)
    if os.getenv("MUSESTER_TESTING"):
        go()
    else:
        threading.Thread(target=go, daemon=True, name=key).start()


def _check_gone(uid):
    """Playlists supprimées depuis Spotify : retirées de l'app (5.29). En
    arrière-plan (5.50) : l'appel à Spotify retardait l'affichage ; une
    playlist supprimée disparaît au rafraîchissement suivant."""
    from daily import gone
    _in_background(f"gone:{uid}", lambda: gone.check(uid), every=0)


# ----------------------------------------------------------------- daily
@bp.route("/api/today")
@auth
def today(uid):
    day = _day()
    if request.args.get("only") == "suggestions":
        # Les titres proposés à part (5.58) : seuls à demander la bibliothèque
        # entière (4 s à froid), ils n'attendent plus le reste des questions
        from daily.questions import first_suggestions
        return ok(first_suggestions(uid, day))
    hour = int(request.args.get("hour", 9))
    return ok(build_questions(uid, day, hour, with_suggestions=request.args.get("lite") != "1"))


@bp.route("/api/today/suggestions")
@auth
def today_suggestions(uid):
    """Renouveler les titres proposés le matin : n nouveaux, différents de
    ceux déjà montrés et de ceux déjà cochés (5.19)."""
    from daily.seeds import suggest
    ids = lambda k: [x for x in (request.args.get(k) or "").split(",") if x.isalnum()][:200]
    n = max(1, min(9, int(request.args.get("n", 9) or 9)))
    return ok(suggest(uid, _day(), n=n, exclude=ids("exclude"), keep=ids("keep"),
                      round_=int(request.args.get("round", 1) or 1)))


@bp.route("/api/today/groups", methods=["POST"])
@auth
def today_groups(uid):
    """Aperçu, avant de composer, des titres cochés qui partageront une
    playlist (5.52) : [{ids}], dans l'ordre des titres."""
    from engine.compose import group_sounds
    from daily.generate import sound_answers
    b = request.get_json(silent=True) or {}
    sounds = sound_answers({"sounds": [{"id": str(x.get("id")), "apart": bool(x.get("apart"))}
                                       for x in (b.get("sounds") or []) if isinstance(x, dict) and x.get("id")]})
    if len(sounds) < 2:
        return ok([{"ids": [x["id"]]} for x in sounds])
    params = merged(settings_get(uid).get("engine"))
    groups = group_sounds(cached_catalog(uid, params), sounds, params)
    return ok([{"ids": [x["id"] for x in g]} for g in groups])


@bp.route("/api/generate", methods=["POST"])
@auth
def generate(uid):
    body = request.get_json(silent=True) or {}
    day = _day()
    mode = body.get("mode", "guided")
    answers = body.get("answers") or {}
    ctx = body.get("context")
    if ctx and not is_sound(ctx):
        return err("Playlist inconnue")
    job_id = jobs.start("generate", uid, gen.run, uid, day, mode, answers, ctx)
    return ok({"job_id": job_id})


@bp.route("/api/playlists")
@auth
def playlists(uid):
    day = request.args.get("day")
    one = request.args.get("id")
    if not one:
        _check_gone(uid)
    if one:  # une playlist précise : du jour ou gardée (depuis un titre)
        rows = fetchall("""SELECT * FROM managed_playlists WHERE user_id = ? AND spotify_id = ?
                           AND status IN ('active', 'kept')""", (uid, one))
    elif day:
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
                     "rules": ex.get("rules"), "moments": ex.get("moments"),
                     "kept": r["status"] == "kept", "settings": ex.get("settings"),
                     "understood": ex.get("understood"),
                     "moment_label": (((ex.get("intent") or {}).get("moments") or {}).get(r["context"]) or {}).get("label"),
                     "from": ({**ex["from"], "cover": (meta.get(ex["from"]["id"]) or {}).get("cover")}
                              if (ex.get("from") or {}).get("kind") == "track" else ex.get("from")),
                     "families": [{"family": f, "label": FAMILY_FR.get(f, f), "share": sh}
                                  for f, sh in (ex.get("families") or [])[:4]],
                     "theme_label": FAMILY_FR.get(((ex.get("families") or [[ex.get("theme")]])[0][0]), ""),
                     "covers": _covers(jloads(r["track_ids"], []), meta)})
        if detail:
            item["tracks"] = [{**meta.get(t, {"id": t}), **(ex.get("explain", {}).get(t, {}))}
                              for t in jloads(r["track_ids"], [])]
            item["targets"] = ex.get("targets")
            item["pool_size"] = ex.get("pool_size")
        out.append(item)
    return ok(out)


@bp.route("/api/playlists/<sid>/track/<tid>/remove", methods=["POST"])
@auth
def playlist_remove_track(uid, sid, tid):
    """Retirer un titre d'une playlist du jour : « pas ici » (here_possible /
    here_excluded), « pas aujourd'hui » (today) ou « plus jamais » (never).
    Remplacé aussitôt par le meilleur candidat suivant."""
    mode = (request.get_json(silent=True) or {}).get("mode")
    try:
        res = edit_mod.remove_from_playlist(uid, sid, tid, mode)
    except ValueError as e:
        return err(str(e))
    except LookupError as e:
        return err(str(e), 404)
    if res["replacement"]:
        res["track"] = {**_track_meta([res["replacement"]]).get(res["replacement"], {}), **res["explain"]}
    return ok(res)


@bp.route("/api/playlists/<sid>/duel", methods=["GET", "POST"])
@auth
def playlist_duel(uid, sid):
    """Duel « lequel va mieux ici ? » (5.22)."""
    from daily import duels
    try:
        if request.method == "GET":
            return ok(duels.next_duel(uid, sid))
        b = request.get_json(silent=True) or {}
        if b.get("choice") not in ("inside", "outside", "none") or not b.get("inside") or not b.get("outside"):
            return err("Choix invalide")
        res = duels.decide(uid, sid, b["inside"], b["outside"], b["choice"])
    except LookupError as e:
        return err(str(e), 404)
    if res.get("replacement"):
        res["track"] = _track_meta([res["replacement"]]).get(res["replacement"])
    return ok(res)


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
                       WHERE user_id = ? ORDER BY created_at DESC LIMIT 120""", (uid,))
    for r in rows:
        r["summary"] = jloads(r["summary"])
        r["answers"] = jloads(r["answers"])
    # Écoutes effectives des propositions (signal « proposé » ≠ « écouté »)
    stats = fetchone("""SELECT COUNT(*) AS proposed,
                        SUM(CASE WHEN EXISTS (SELECT 1 FROM plays x WHERE x.user_id = p.user_id
                            AND x.track_id = p.track_id AND x.played_at >= p.proposed_at) THEN 1 ELSE 0 END) AS heard
                        FROM proposals p WHERE p.user_id = ?""", (uid,))
    adopted = fetchone("SELECT COUNT(*) AS n FROM discovery WHERE user_id = ? AND status = 'adopted'", (uid,))
    # Qualité de chaque playlist : écoutée depuis Musester, jusqu'où
    from engine.signals import playlist_reach
    props = fetchall("""SELECT playlist_id, day, track_id, position, proposed_at FROM proposals
                        WHERE user_id = ? AND day >= ?""", (uid, rows[-1]["day"] if rows else "9999"))
    plays = fetchall("""SELECT track_id, played_at, context_uri FROM plays WHERE user_id = ?
                        AND context_uri LIKE ? AND played_at >= ?""",
                     (uid, "spotify:playlist:%", rows[-1]["day"] if rows else "9999"))
    reach = playlist_reach(props, plays)
    for r in rows:
        for p in (r["summary"] or {}).get("playlists", []):
            rc = reach.get((p.get("spotify_id"), r["day"]))
            if rc:
                p["listen"] = {"heard": len(rc["heard"]), "reached": rc["reached"] + 1}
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
    catalog = cached_catalog(uid, params)
    if tid not in catalog["tracks"] and fetchone(
            "SELECT 1 AS x FROM library WHERE user_id = ? AND track_id = ? AND removed_at IS NULL", (uid, tid)):
        catalog = load_catalog(uid, params, with_meta=True)  # like tout neuf : pas encore en cache
    refresh_track(catalog, uid, tid, params)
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
                            "level": "ideal" if r["fit"] >= 0.75 else "ok" if r["status"] == "compatible" else "no",
                            "human": ("ctx:" + c) in (out["features"] or {})}
                           for c, r in ex["contexts"].items() if c not in CONTEXT_MERGE]
        out["reviewed"] = bool(t.get("reviewed"))
        # Fiche déjà vérifiée ou corrigée par d'autres personnes (chacun garde ses corrections)
        others = fetchone("""SELECT COUNT(DISTINCT user_id) AS n FROM (
                                 SELECT user_id FROM track_reviews WHERE track_id = ? AND user_id <> ?
                                 UNION SELECT user_id FROM feature_overrides
                                 WHERE track_id = ? AND user_id <> ? AND source = 'human') x""", (tid, uid, tid, uid))
        out["others_reviewed"] = others["n"] if others else 0
        from engine.signals import PHASE_FR
        out["listening"] = {"phase": PHASE_FR.get(t.get("phase") or "", ""), "loops": t.get("loops", 0),
                            "musester": t.get("musester_plays", 0), "skips_21d": t.get("skips_21d", 0),
                            "tired": (t.get("fatigue") or 0) >= 0.5}
        out["family_label"] = FAMILY_FR.get((t.get("f") or {}).get("family"), "")
        out["audio"] = t.get("audio")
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
    _mark_reviewed(uid, tid)
    return ok({"saved": True})


@bp.route("/api/track/<tid>/contexts", methods=["PUT"])
@auth
def track_contexts(uid, tid):
    """Plusieurs contextes d'un coup : {values: {contexte: 0..3 | null}}.
    null = laisser l'IA décider (la correction est effacée)."""
    values = (request.get_json(silent=True) or {}).get("values") or {}
    if not isinstance(values, dict) or any(c not in BASE_CONTEXTS for c in values):
        return err("Contexte inconnu")
    conf = merged(settings_get(uid).get("engine"))["confidence"]["human"]
    now = now_iso()
    for c, v in values.items():
        if v is None:
            execute("DELETE FROM feature_overrides WHERE user_id = ? AND track_id = ? AND feature = ?",
                    (uid, tid, "ctx:" + c))
            continue
        if not isinstance(v, int) or not 0 <= v <= 3:
            return err("Niveau invalide (0 à 3)")
        execute("""INSERT INTO feature_overrides (user_id, track_id, feature, value, source, confidence, updated_at)
                   VALUES (?, ?, ?, ?, 'human', ?, ?)
                   ON CONFLICT (user_id, track_id, feature) DO UPDATE SET value = excluded.value,
                   source = excluded.source, confidence = excluded.confidence, updated_at = excluded.updated_at""",
                (uid, tid, "ctx:" + c, jdumps(v), conf, now))
    if any(v is not None for v in values.values()):
        _mark_reviewed(uid, tid)
    return ok({"saved": True})


@bp.route("/api/track/<tid>/siblings")
@auth
def track_siblings(uid, tid):
    scope = request.args.get("scope", "album")
    if scope not in ("album", "artist"):
        return err("scope invalide")
    return ok(edit_mod.siblings(uid, tid, scope))


_PROPAGATABLE = {"family", "energy", "valence", "heaviness", "tempo", "vocals", "lyrics_focus", "texture",
                 "danceability", "moods"}


@bp.route("/api/track/<tid>/propagate", methods=["POST"])
@auth
def track_propagate(uid, tid):
    """Étendre une correction à d'autres titres (album, artiste) cochés."""
    b = request.get_json(silent=True) or {}
    feature, ids = b.get("feature"), b.get("track_ids") or []
    ok_feature = feature in _PROPAGATABLE or (isinstance(feature, str) and feature.startswith("ctx:")
                                              and feature[4:] in CONTEXTS)
    if not ok_feature or not isinstance(ids, list):
        return err("Paramètres invalides")
    allowed = {s["id"] for sc in ("album", "artist") for s in edit_mod.siblings(uid, tid, sc)}
    n = edit_mod.propagate(uid, feature, b.get("value"), [i for i in ids if i in allowed])
    return ok({"applied": n})


def _mark_reviewed(uid, tid):
    execute("""INSERT INTO track_reviews (user_id, track_id, reviewed_at) VALUES (?, ?, ?)
               ON CONFLICT (user_id, track_id) DO UPDATE SET reviewed_at = excluded.reviewed_at""",
            (uid, tid, now_iso()))


@bp.route("/api/track/<tid>/review", methods=["PUT", "DELETE"])
@auth
def track_review(uid, tid):
    if request.method == "DELETE":
        execute("DELETE FROM track_reviews WHERE user_id = ? AND track_id = ?", (uid, tid))
        return ok({"reviewed": False})
    _mark_reviewed(uid, tid)
    return ok({"reviewed": True})


MAX_DEEPEN = 3  # « À explorer » : 3 à la fois, sinon les playlists n'ont plus que de l'inconnu


def _deepen_full(uid, scope, item_id):
    """Message d'erreur si on a déjà 3 « À explorer » (hors celui-ci), sinon None."""
    rows = [r for r in fetchall("SELECT scope, item_id, label FROM priorities WHERE user_id = ? AND status = 'deepen'",
                                (uid,)) if (r["scope"], r["item_id"]) != (scope, item_id)]
    if len(rows) < MAX_DEEPEN:
        return None
    names = ", ".join(r["label"] or "?" for r in rows)
    return f"Déjà {len(rows)} « À explorer » ({names}) : retires-en un d'abord"


@bp.route("/api/priority", methods=["PUT"])
@auth
def set_priority(uid):
    b = request.get_json(silent=True) or {}
    if b.get("scope") not in ("artist", "album", "track") or b.get("status") not in STATUSES or not b.get("item_id"):
        return err("Paramètres invalides")
    if b["status"] == "deepen":
        full = _deepen_full(uid, b["scope"], b["item_id"])
        if full:
            return err(full)
    if b["status"] == "normal":
        execute("DELETE FROM priorities WHERE user_id = ? AND scope = ? AND item_id = ?", (uid, b["scope"], b["item_id"]))
    else:
        execute("""INSERT INTO priorities (user_id, scope, item_id, status, label, updated_at) VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT (user_id, scope, item_id) DO UPDATE SET status = excluded.status,
                   label = COALESCE(excluded.label, priorities.label), updated_at = excluded.updated_at""",
                (uid, b["scope"], b["item_id"], b["status"], b.get("label"), now_iso()))
    if b["scope"] == "track":
        _mark_reviewed(uid, b["item_id"])
    return ok({"saved": True})


@bp.route("/api/arbitrage")
@auth
def arbitrage_list(uid):
    """Désaccords IA ↔ écoute à trancher, classés par impact."""
    from daily import arbitrate
    params = merged(settings_get(uid).get("engine"))
    return ok(arbitrate.pending(uid, cached_catalog(uid, params), params))


@bp.route("/api/arbitrage", methods=["POST"])
@auth
def arbitrage_decide(uid):
    """{track_id, feature, value} ; value null = « je ne sais pas »."""
    from daily import arbitrate
    b = request.get_json(silent=True) or {}
    tid, feature = b.get("track_id"), b.get("feature")
    if not tid or not feature:
        return err("track_id et feature requis")
    params = merged(settings_get(uid).get("engine"))
    try:
        res = arbitrate.decide(uid, tid, feature, b.get("value"), params["confidence"]["human"])
    except ValueError as e:
        return err(str(e))
    refresh_track(cached_catalog(uid, params), uid, tid, params)
    return ok(res)


@bp.route("/api/previews", methods=["POST"])
@auth
def track_previews(uid):
    """Quels titres ont un extrait jouable maintenant (le bouton « écouter »
    n'apparaît que pour eux) ; renvoie aussi le lien, à jouer tel quel."""
    from daily import arbitrate
    ids = [i for i in ((request.get_json(silent=True) or {}).get("ids") or []) if isinstance(i, str) and i.isalnum()]
    return ok(arbitrate.previews(ids))


@bp.route("/api/suggestions")
@auth
def suggestions(uid):
    from daily import suggest
    params = merged(settings_get(uid).get("engine"))
    return ok(suggest.suggestions(uid, cached_catalog(uid, params)))


@bp.route("/api/explore", methods=["POST"])
@auth
def explore(uid):
    """Passe un artiste / album en « À explorer » et va chercher tout de suite
    quelques titres inconnus (distillés ensuite 2-3 par jour)."""
    from ingest import discovery
    b = request.get_json(silent=True) or {}
    if b.get("scope") not in ("artist", "album") or not b.get("item_id"):
        return err("Paramètres invalides")
    full = _deepen_full(uid, b["scope"], b["item_id"])
    if full:
        return err(full)
    execute("""INSERT INTO priorities (user_id, scope, item_id, status, label, updated_at) VALUES (?, ?, ?, 'deepen', ?, ?)
               ON CONFLICT (user_id, scope, item_id) DO UPDATE SET status = excluded.status,
               label = COALESCE(excluded.label, priorities.label), updated_at = excluded.updated_at""",
            (uid, b["scope"], b["item_id"], b.get("label"), now_iso()))
    invalidate(uid)
    return ok({"job_id": jobs.start("explore", uid, discovery.explore_now, uid, b["scope"], b["item_id"])})


@bp.route("/api/suggestions/dismiss", methods=["POST"])
@auth
def suggestion_dismiss(uid):
    from daily import suggest
    b = request.get_json(silent=True) or {}
    if b.get("scope") not in ("artist", "album") or not b.get("item_id"):
        return err("Paramètres invalides")
    suggest.dismiss(uid, b["scope"], b["item_id"])
    return ok({"dismissed": True})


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


@bp.route("/api/discovery")
@auth
def discovery_pool(uid):
    # Doublons d'éditions : recalculer ta mémoire d'écoute prend ~1 s, fait
    # en arrière-plan au plus toutes les 10 min (et à chaque collecte)
    _in_background(f"dedupe:{uid}", lambda: disc_mod.dedupe(uid), every=600)
    recent = fetchall("""SELECT p.track_id, p.day, m.name AS playlist,
                         CASE WHEN EXISTS (SELECT 1 FROM plays x WHERE x.user_id = p.user_id AND x.track_id = p.track_id
                              AND x.played_at >= p.proposed_at) THEN 1 ELSE 0 END AS heard,
                         d.reason, d.status
                         FROM proposals p JOIN discovery d ON d.user_id = p.user_id AND d.track_id = p.track_id
                         LEFT JOIN managed_playlists m ON m.spotify_id = p.playlist_id
                         WHERE p.user_id = ? ORDER BY p.proposed_at DESC LIMIT 60""", (uid,))
    seen, rec = set(), []
    for r in recent:
        if r["track_id"] in seen or r["status"] in ("rejected", "duplicate"):
            continue
        seen.add(r["track_id"])
        rec.append(r)
    rmeta = _track_meta([r["track_id"] for r in rec[:30]])
    rows = fetchall("""SELECT d.track_id, d.source, d.reason, d.status, d.added_at, d.quality FROM discovery d
                       WHERE d.user_id = ? ORDER BY d.added_at DESC LIMIT 150""", (uid,))
    meta = _track_meta([r["track_id"] for r in rows])
    counts = fetchall("SELECT source, status, COUNT(*) AS n FROM discovery WHERE user_id = ? GROUP BY source, status",
                      (uid,))
    return ok({"items": [{**r, **meta.get(r["track_id"], {})} for r in rows], "counts": counts,
               "recent": [{**r, **rmeta.get(r["track_id"], {}), "playlist": (r["playlist"] or "").split(" — ")[0]}
                          for r in rec[:30]]})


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


# ------------------------------------------------------------------ home
@bp.route("/api/home")
@auth
def home(uid):
    _check_gone(uid)
    day = _day()
    plays = fetchall("""SELECT track_id, MAX(played_at) AS at FROM plays WHERE user_id = ? GROUP BY track_id
                        ORDER BY at DESC LIMIT 12""", (uid,))
    likes = fetchall("""SELECT track_id, added_at FROM library WHERE user_id = ? AND removed_at IS NULL
                        ORDER BY added_at DESC LIMIT 12""", (uid,))
    perms = fetchall("""SELECT spotify_id, name, track_ids FROM managed_playlists WHERE user_id = ?
                        AND status = 'kept' ORDER BY created_at DESC LIMIT 10""", (uid,))
    todays = fetchall("""SELECT track_ids, name FROM managed_playlists WHERE user_id = ? AND day = ? AND status = 'active'""",
                      (uid, day))
    liked = {r["track_id"] for r in fetchall("SELECT track_id FROM library WHERE user_id = ? AND removed_at IS NULL", (uid,))}
    disc_today = []
    for p in todays:
        for t in jloads(p["track_ids"], []):
            if t not in liked and t not in [d[0] for d in disc_today]:
                disc_today.append((t, p["name"].split(" — ")[0]))
    ids = [r["track_id"] for r in plays] + [r["track_id"] for r in likes] + [d[0] for d in disc_today[:12]]
    cover_ids = [t for p in perms for t in jloads(p["track_ids"], [])[:8]]
    meta = _track_meta(list(set(ids + cover_ids)))
    reviewed = fetchone("SELECT COUNT(*) AS n FROM track_reviews WHERE user_id = ?", (uid,))
    return ok({
        "recent_plays": [meta[r["track_id"]] | {"at": r["at"]} for r in plays if r["track_id"] in meta],
        "recent_likes": [meta[r["track_id"]] | {"at": r["added_at"]} for r in likes if r["track_id"] in meta],
        "discoveries": [meta[t] | {"playlist": n} for t, n in disc_today[:12] if t in meta],
        "mine": [{"spotify_id": p["spotify_id"], "name": p["name"],
                        "count": len(jloads(p["track_ids"], [])), "covers": _covers(jloads(p["track_ids"], []), meta)}
                       for p in perms],
        "reviewed": reviewed["n"] if reviewed else 0,
    })


# --------------------------------------------------------------- browse
@bp.route("/api/browse")
@auth
def browse(uid):
    """Parcourir ses likes par type, sans connaître les titres par cœur."""
    kind = request.args.get("kind", "track")
    qv = norm(request.args.get("q", ""))
    offset = max(0, int(request.args.get("offset", 0) or 0))
    filt = request.args.get("filter", "all")
    limit = 50
    prios = {(r["scope"], r["item_id"]): r["status"] for r in
             fetchall("SELECT scope, item_id, status FROM priorities WHERE user_id = ?", (uid,))}
    rows = fetchall("""SELECT t.id, t.name, t.artist_ids, t.artist_names, t.album_id, t.album_name, t.cover_url,
                              l.added_at FROM library l JOIN tracks t ON t.id = l.track_id
                       WHERE l.user_id = ? AND l.removed_at IS NULL ORDER BY l.added_at DESC""", (uid,))
    by_artist, by_album = request.args.get("artist"), request.args.get("album")
    if kind == "track":
        reviewed = {r["track_id"] for r in fetchall("SELECT track_id FROM track_reviews WHERE user_id = ?", (uid,))}
        others = {r["track_id"] for r in fetchall("""SELECT track_id FROM track_reviews WHERE user_id <> ?
                                                     UNION SELECT track_id FROM feature_overrides
                                                     WHERE user_id <> ? AND source = 'human'""", (uid, uid))}
        items = []
        for r in rows:
            names = jloads(r["artist_names"], [])
            if by_artist and by_artist not in jloads(r["artist_ids"], []):
                continue
            if by_album and r["album_id"] != by_album:
                continue
            if qv and qv not in norm(r["name"] + " " + " ".join(names) + " " + (r["album_name"] or "")):
                continue
            rv = r["id"] in reviewed
            if (filt == "reviewed" and not rv) or (filt == "todo" and rv):
                continue
            items.append({"id": r["id"], "name": r["name"], "sub": ", ".join(names), "cover": r["cover_url"],
                          "status": prios.get(("track", r["id"]), "normal"), "reviewed": rv,
                          "others": r["id"] in others})
    elif kind == "album":
        agg = {}
        for r in rows:
            a = agg.setdefault(r["album_id"], {"id": r["album_id"], "name": r["album_name"], "n": 0,
                                               "sub": ", ".join(jloads(r["artist_names"], [])[:2]),
                                               "cover": r["cover_url"], "last": r["added_at"]})
            a["n"] += 1
        items = [a for a in agg.values() if a["name"] and (not qv or qv in norm(a["name"] + " " + a["sub"]))]
        items.sort(key=lambda a: (-a["n"], a["name"].lower()))
        for a in items:
            a["status"] = prios.get(("album", a["id"]), "normal")
    else:
        agg = {}
        for r in rows:
            for aid, name in zip(jloads(r["artist_ids"], []), jloads(r["artist_names"], [])):
                a = agg.setdefault(aid, {"id": aid, "name": name, "n": 0, "cover": None})
                a["n"] += 1
        imgs = {}
        ids = list(agg)
        for i in range(0, len(ids), 400):
            chunk = ids[i:i + 400]
            ph = ",".join("?" * len(chunk))
            for r in fetchall(f"SELECT id, image_url, genres FROM artists WHERE id IN ({ph})", chunk):
                imgs[r["id"]] = r
        items = [a for a in agg.values() if not qv or qv in norm(a["name"])]
        items.sort(key=lambda a: (-a["n"], a["name"].lower()))
        for a in items:
            im = imgs.get(a["id"]) or {}
            a["cover"] = im.get("image_url")
            a["sub"] = ", ".join(jloads(im.get("genres"), [])[:2]) if im else ""
            a["status"] = prios.get(("artist", a["id"]), "normal")
    if filt in ("must", "favorite", "deepen", "avoid"):
        items = [i for i in items if i["status"] == filt]
    return ok({"items": items[offset:offset + limit], "total": len(items), "offset": offset})


# ----------------------------------------------------------------- rules
@bp.route("/api/rules", methods=["GET", "POST", "PUT"])
@auth
def rules_root(uid):
    if request.method == "POST":
        text = ((request.get_json(silent=True) or {}).get("text") or "").strip()
        if len(text) < 4:
            return err("Écris ta règle en quelques mots")
        return ok(rules_mod.add(uid, text))
    data = rules_mod.get(uid)
    if request.method == "PUT":
        data["enabled"] = bool((request.get_json(silent=True) or {}).get("enabled"))
        rules_mod.save(uid, data)
    return ok(data)


@bp.route("/api/rules/<rid>", methods=["PUT", "DELETE"])
@auth
def rules_item(uid, rid):
    data = rules_mod.get(uid)
    if request.method == "DELETE":
        data["items"] = [i for i in data["items"] if i["id"] != rid]
    else:
        b = request.get_json(silent=True) or {}
        for i in data["items"]:
            if i["id"] == rid:
                if "on" in b:
                    i["on"] = bool(b["on"])
                if b.get("text"):
                    i.update({"text": b["text"].strip()[:300], **rules_mod.compile_rule(b["text"])})
    rules_mod.save(uid, data)
    return ok(data)


# ------------------------------------------------------------ playlists depuis un titre (5.21)
@bp.route("/api/mine", methods=["GET", "POST"])
@auth
def mine_root(uid):
    """Tes playlists gardées, créées depuis un titre (remplacent les
    « permanentes »). POST {id, settings} : en crée une (job)."""
    if request.method == "GET":
        _check_gone(uid)
    if request.method == "POST":
        b = request.get_json(silent=True) or {}
        tid = (b.get("id") or "").strip()
        if not tid:
            return err("Choisis un titre de départ")
        return ok({"job_id": jobs.start(f"mine-new:{tid}", uid, from_track.create, uid, tid, b.get("settings") or {})})
    rows = fetchall("""SELECT * FROM managed_playlists WHERE user_id = ? AND status = 'kept'
                       ORDER BY created_at DESC""", (uid,))
    meta = _track_meta([t for r in rows for t in jloads(r["track_ids"], [])[:8]])
    out = []
    for r in rows:
        ex = jloads(r["explain"], {}) or {}
        ids = jloads(r["track_ids"], [])
        out.append({"spotify_id": r["spotify_id"], "name": r["name"], "count": len(ids),
                    "minutes": round((r["duration_ms"] or 0) / 60000), "covers": _covers(ids, meta),
                    "settings": ex.get("settings"), "understood": ex.get("understood"),
                    "from": ex.get("from"), "updated_at": r["updated_at"]})
    return ok(out)


@bp.route("/api/mine/<sid>", methods=["POST", "DELETE"])
@auth
def mine_item(uid, sid):
    if request.method == "DELETE":
        try:
            from_track.delete(uid, sid)
        except LookupError as e:
            return err(str(e), 404)
        return ok({"deleted": True})
    b = request.get_json(silent=True) or {}
    return ok({"job_id": jobs.start(f"mine:{sid}", uid, from_track.refresh, uid, sid, b.get("settings"))})


@bp.route("/api/spotify/search")
@auth
def spotify_search(uid):
    """N'importe quel titre sur Spotify, pour partir de là."""
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return ok([])
    sp = Spotify(get_valid_token(uid))
    res = sp.search_tracks(q, limit=12)
    return ok([{"id": t["id"], "name": t["name"], "artists": [a["name"] for a in t.get("artists") or []],
                "album": (t.get("album") or {}).get("name"),
                "cover": ((t.get("album") or {}).get("images") or [{}])[-1].get("url")} for t in res if t])


@bp.route("/api/import/history", methods=["POST"])
@auth
def import_history(uid):
    """Historique d'écoute complet (export Spotify) : fichiers JSON ou zip."""
    from ingest import history_import
    files = request.files.getlist("files")
    blobs = [(f.filename or "x.json", f.read()) for f in files if f]
    if not blobs:
        return err("Aucun fichier reçu")
    try:
        sp = Spotify(get_valid_token(uid))
    except Exception:
        sp = None
    return ok({"job_id": jobs.start("import", uid, history_import.run, uid, blobs, sp)})


@bp.route("/api/vocab")
def vocab():
    return ok({"families": FAMILY_LIST, "moods": MOODS, "tempos": TEMPOS, "vocals": VOCALS, "textures": TEXTURES,
               "contexts": {k: v["desc"] for k, v in BASE_CONTEXTS.items()}, "statuses": STATUSES,
               "status_order": STATUS_ORDER, "status_fr": STATUS_FR, "family_fr": FAMILY_FR,
               "universes": UNIVERSES, "family_universe": FAMILIES})


# ------------------------------------------------------------------ cron
_last_collect = [0.0]


@bp.route("/api/cron/collect", methods=["GET", "POST"])
def cron_collect():
    """Collecte périodique des écoutes (Recently Played ne garde que 50
    titres). Sans effet de bord risqué, limité à un passage / 10 min.
    Réservée à GitHub Actions : jeton secret dans l'en-tête X-Cron-Token."""
    given = request.headers.get("X-Cron-Token", "")
    if not config.CRON_TOKEN or not hmac.compare_digest(given, config.CRON_TOKEN):
        return err("Forbidden", 403)
    if time.time() - _last_collect[0] < 600:
        return ok({"skipped": True})
    res = prep.collect_all()
    _last_collect[0] = time.time()
    return ok(res)
