"""Corrections faites depuis une playlist générée, et extension d'une
correction à tout un album ou à un artiste.

Retirer un titre d'une playlist du jour (trois intentions différentes) :
- here     : « pas ici » → « je l'aime bien, mais pas dans CETTE playlist » :
             il en sort et n'y revient pas, même après « Refaire » ; rien
             n'est appris sur le titre, il reste proposé partout ailleurs ;
- today    : « pas aujourd'hui » → écarté pour la journée, rien d'appris ;
- never    : « plus jamais » → statut « Pas pour moi » sur le titre.
Dans tous les cas le titre est remplacé par le meilleur candidat suivant,
sans recomposer la playlist (cf. engine.compose.pick_replacement).
"""
import threading
import logging

from daily import rules as rules_mod
from db import fetchone, fetchall, execute, executemany
from engine.compose import pick_replacement, family_mix, CATEGORIES
from engine.vocab import is_sound
from engine.data import cached_catalog, refresh_track
from engine.params import merged
from services.auth import get_valid_token
from services.spotify import Spotify
from util import jloads, jdumps, now_iso, settings_get, state_get, state_set

logger = logging.getLogger(__name__)

MODES = ("here_possible", "here_excluded", "today", "never")


def skipped_today(user_id: str, day: str) -> set:
    s = state_get(user_id, "skip_today") or {}
    return set(s.get("ids", [])) if s.get("day") == day else set()


def _skip_today(user_id: str, day: str, tid: str):
    ids = skipped_today(user_id, day) | {tid}
    state_set(user_id, "skip_today", {"day": day, "ids": sorted(ids)})


def _override(user_id: str, tid: str, feature: str, value, conf: float):
    execute("""INSERT INTO feature_overrides (user_id, track_id, feature, value, source, confidence, updated_at)
               VALUES (?, ?, ?, ?, 'human', ?, ?)
               ON CONFLICT (user_id, track_id, feature) DO UPDATE SET value = excluded.value,
               source = excluded.source, confidence = excluded.confidence, updated_at = excluded.updated_at""",
            (user_id, tid, feature, jdumps(value), conf, now_iso()))


def mark_reviewed(user_id: str, tid: str):
    execute("""INSERT INTO track_reviews (user_id, track_id, reviewed_at) VALUES (?, ?, ?)
               ON CONFLICT (user_id, track_id) DO UPDATE SET reviewed_at = excluded.reviewed_at""",
            (user_id, tid, now_iso()))


_LOCKS, _LOCKS_GUARD = {}, threading.Lock()


def remove_from_playlist(user_id: str, sid: str, tid: str, mode: str, sp=None) -> dict:
    """Une seule correction à la fois par playlist : deux « pas ici » rapides
    prenaient sinon le même remplaçant (et le second effaçait le premier)."""
    if mode not in MODES:
        raise ValueError("Choix inconnu")
    with _LOCKS_GUARD:
        lock = _LOCKS.setdefault(sid, threading.Lock())
    with lock:
        return _remove(user_id, sid, tid, mode, sp)


def _remove(user_id: str, sid: str, tid: str, mode: str, sp=None) -> dict:
    # Ce que tu as changé dans Spotify d'abord (5.54) : sinon effacé à la réécriture
    from daily.playlist_sync import before_write
    before_write(user_id, sid, sp)
    row = fetchone("SELECT * FROM managed_playlists WHERE spotify_id = ? AND user_id = ? AND status IN ('active', 'kept')",
                   (sid, user_id))
    if not row:
        raise LookupError("Playlist introuvable")
    ids = jloads(row["track_ids"], [])
    if tid not in ids:
        raise LookupError("Ce titre n'est plus dans la playlist")
    ctx, day = row["context"], row["day"]
    params = merged(settings_get(user_id).get("engine"))

    # 1. Ce que la correction apprend (ou pas)
    if mode in ("here_possible", "here_excluded") and is_sound(ctx):
        # Playlist autour d'un titre : son emplacement (sound1…) change de
        # titre de départ chaque jour, une correction « ce contexte » n'y
        # voudrait rien dire. Le retrait suffit : le titre et ses proches
        # voisins sont écartés des remplaçants de cette playlist.
        pass
    elif mode in ("here_possible", "here_excluded"):
        _override(user_id, tid, "ctx:" + ctx, 1 if mode == "here_possible" else 0, params["confidence"]["human"])
        mark_reviewed(user_id, tid)
    elif mode == "never":
        execute("""INSERT INTO priorities (user_id, scope, item_id, status, label, updated_at)
                   VALUES (?, 'track', ?, 'avoid', NULL, ?)
                   ON CONFLICT (user_id, scope, item_id) DO UPDATE SET status = excluded.status,
                   updated_at = excluded.updated_at""", (user_id, tid, now_iso()))
        mark_reviewed(user_id, tid)
    if mode in ("today", "never"):
        _skip_today(user_id, day, tid)  # plus dans aucune playlist aujourd'hui

    # 2. Remplaçant : même contexte, même thème, compte tenu du reste
    ex = jloads(row["explain"], {}) or {}
    intent = dict(ex.get("intent") or {"contexts": [ctx], "discovery": 0.4})
    intent["rules"] = rules_mod.active(user_id)
    catalog = cached_catalog(user_id, params)
    refresh_track(catalog, user_id, tid, params)
    others = fetchall("""SELECT track_ids FROM managed_playlists WHERE user_id = ? AND day = ? AND status = 'active'
                         AND spotify_id != ?""", (user_id, day, sid))
    day_used = {}
    for o in others:
        for t in jloads(o["track_ids"], []):
            day_used[t] = day_used.get(t, 0) + 1
    removed_ever = set(ex.get("removed") or [])
    rest = [t for t in ids if t != tid]
    new_id, new_ex = checked_replacement(catalog, intent, params, ctx, ex.get("theme") or "pop", rest,
                                         excluded=skipped_today(user_id, day) | removed_ever | {tid},
                                         day_used=day_used, seed=len(removed_ever) + 1,
                                         removed=removed_ever | {tid})
    ex["intent"] = {**(ex.get("intent") or {}), "notes": intent.get("notes") or {}}
    new_ids = [new_id if t == tid else t for t in ids] if new_id else rest

    # 3. Spotify puis base
    sp = sp or Spotify(get_valid_token(user_id))
    sp.replace_items(sid, new_ids)
    explain = ex.get("explain") or {}
    explain.pop(tid, None)
    if new_id:
        explain[new_id] = new_ex
    tracks = catalog["tracks"]
    mix = {c: 0 for c in CATEGORIES}
    for t in new_ids:
        c = (explain.get(t) or {}).get("cat")
        if c in mix:
            mix[c] += 1
    known = [t for t in new_ids if t in tracks]
    dur = sum((tracks[t].get("duration_ms") or 200000) for t in known)
    ex.update({"explain": explain, "mix": mix, "families": family_mix(known, tracks),
               "removed": sorted(removed_ever | {tid})})
    execute("UPDATE managed_playlists SET track_ids = ?, explain = ?, duration_ms = ?, updated_at = ? "
            "WHERE spotify_id = ?", (jdumps(new_ids), jdumps(ex), dur, now_iso(), sid))
    execute("DELETE FROM proposals WHERE user_id = ? AND playlist_id = ? AND track_id = ? AND day = ?",
            (user_id, sid, tid, day))
    if new_id:
        executemany("""INSERT INTO proposals (user_id, playlist_id, track_id, day, proposed_at, category, position, context)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
                    [(user_id, sid, new_id, day, now_iso(), new_ex["cat"], new_ids.index(new_id), ctx)])
    return {"replacement": new_id, "explain": new_ex, "position": ids.index(tid)}


def checked_replacement(catalog, intent, params, ctx, theme_name, rest, excluded, **kw):
    """Le remplaçant passe par la même vérification que la playlist (5.51) :
    pas encore noté pour ta demande ou ton thème → noté par l'IA ; s'il la
    contredit, on en prend un autre (3 essais). Les notes rejoignent celles
    de la playlist."""
    from daily import theme
    note = (intent.get("notes") or {}).get(ctx) or {}
    excluded = set(excluded)
    new_id, new_ex = None, None
    for _ in range(3):
        new_id, new_ex = pick_replacement(catalog, intent, params, ctx, theme_name, rest, excluded=excluded, **kw)
        if not new_id:
            break
        if note.get("theme") and new_id not in (note.get("theme_scores") or {}):
            got = theme.score(catalog["tracks"], [new_id], note["theme"], note.get("ask") or "")
            note["theme_scores"] = {**(note.get("theme_scores") or {}), **got}
            bad = got.get(new_id, 1) == 0
        elif note.get("ask") and new_id not in (note.get("ask_scores") or {}):
            got = theme.fit(catalog["tracks"], [new_id], note["ask"])
            note["ask_scores"] = {**(note.get("ask_scores") or {}), **got}
            bad = got.get(new_id, 1) == 0
        else:
            break
        if not bad:
            break
        excluded.add(new_id)
        new_id, new_ex = None, None
    return new_id, new_ex


# ---------------------------------------------------- extension d'une correction
def siblings(user_id: str, tid: str, scope: str) -> list:
    """Les autres titres likés du même album, ou du même artiste principal."""
    t = fetchone("SELECT album_id, artist_ids FROM tracks WHERE id = ?", (tid,))
    if not t:
        return []
    rows = fetchall("""SELECT t.id, t.name, t.album_id, t.album_name, t.artist_ids, t.cover_url
                       FROM library l JOIN tracks t ON t.id = l.track_id
                       WHERE l.user_id = ? AND l.removed_at IS NULL AND t.id != ?""", (user_id, tid))
    if scope == "album":
        out = [r for r in rows if r["album_id"] and r["album_id"] == t["album_id"]]
    else:
        main = (jloads(t["artist_ids"], []) or [None])[0]
        out = [r for r in rows if main and (jloads(r["artist_ids"], []) or [None])[0] == main]
    return [{"id": r["id"], "name": r["name"], "album": r["album_name"], "cover": r["cover_url"]}
            for r in sorted(out, key=lambda r: ((r["album_name"] or ""), r["name"]))]


def propagate(user_id: str, feature: str, value, track_ids: list) -> int:
    """Applique la même correction humaine à d'autres titres (jamais écrasée
    par une nouvelle analyse IA). value None = revenir à l'avis de l'IA."""
    conf = merged(settings_get(user_id).get("engine"))["confidence"]["human"]
    n = 0
    for t in track_ids[:300]:
        if value is None:
            execute("DELETE FROM feature_overrides WHERE user_id = ? AND track_id = ? AND feature = ?",
                    (user_id, t, feature))
        else:
            _override(user_id, t, feature, value, conf)
            mark_reviewed(user_id, t)
        n += 1
    return n
