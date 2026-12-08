"""Duels « lequel va mieux ici ? » (5.22).

Juger dans l'absolu si un titre est « un peu » ou « moyennement » dansant,
personne ne sait. Comparer deux titres pour une playlist donnée, si. Le duel
oppose le titre de la playlist qui y colle le moins et le meilleur candidat
qui n'y est pas :
- tu prends le candidat → il entre à la place de l'autre, tout de suite ;
- tu gardes le titre de la playlist → le candidat ne sera plus reproposé ici ;
- « aucun des deux » → le titre de la playlist sort (remplacé par le suivant).
Chaque choix est retenu (`duels`) : autour du même titre de départ, les
gagnants remontent et les perdants reculent, eux et un peu leurs artistes.
"""
import random

from daily import rules as rules_mod
from daily.edit import remove_from_playlist, skipped_today
from db import fetchall, fetchone, execute, executemany
from engine.compose import family_mix, CATEGORIES
from engine.data import cached_catalog
from engine.params import merged
from services.auth import get_valid_token
from services.spotify import Spotify
from util import jdumps, jloads, now_iso, settings_get


def _row(user_id, sid):
    row = fetchone("""SELECT * FROM managed_playlists WHERE spotify_id = ? AND user_id = ?
                      AND status IN ('active', 'kept')""", (sid, user_id))
    if not row:
        raise LookupError("Playlist introuvable")
    return row


def _seed_ids(ex) -> list:
    fr = ex.get("from") or {}
    return [x for x in (fr.get("ids") or [fr.get("id")]) if x]


def next_duel(user_id: str, sid: str) -> dict:
    """→ {"inside": titre de la playlist, "outside": candidat} ou {} s'il n'y a
    plus rien à comparer."""
    row = _row(user_id, sid)
    ex = jloads(row["explain"], {}) or {}
    ids = jloads(row["track_ids"], [])
    params = merged(settings_get(user_id).get("engine"))
    catalog = cached_catalog(user_id, params)
    tracks = catalog["tracks"]
    seeds = set(_seed_ids(ex))
    seen = {(r["winner"], r["loser"]) for r in fetchall(
        "SELECT winner, loser FROM duels WHERE user_id = ? AND playlist_id = ?", (user_id, sid))}
    judged = {x for p in seen for x in p}
    # Le plus faible de la playlist (hors titres de départ et déjà jugés)
    explain = ex.get("explain") or {}
    inside = sorted((t for t in ids if t not in seeds and t not in judged and t in tracks),
                    key=lambda t: (explain.get(t) or {}).get("util", 0))
    if not inside:
        return {}
    weak = inside[0]
    intent = dict(ex.get("intent") or {"contexts": [row["context"]], "discovery": 0.4})
    intent["rules"] = rules_mod.active(user_id)
    from daily.edit import checked_replacement
    out_tid, _ = checked_replacement(catalog, intent, params, row["context"], ex.get("theme") or "pop",
                                     [t for t in ids if t != weak],
                                     excluded=set(ids) | judged | set(ex.get("removed") or []) |
                                     set(ex.get("duel_out") or []) | skipped_today(user_id, row["day"]),
                                     seed=len(seen) + 7)
    if not out_tid:
        return {}
    from routes import _track_meta
    meta = _track_meta([weak, out_tid])
    pair = [{**meta.get(weak, {"id": weak}), "side": "inside"}, {**meta.get(out_tid, {"id": out_tid}), "side": "outside"}]
    random.shuffle(pair)  # ne pas trahir lequel est déjà dans la playlist
    return {"pair": pair, "done": len(seen)}


def decide(user_id: str, sid: str, inside: str, outside: str, choice: str) -> dict:
    """choice : 'inside' | 'outside' | 'none'."""
    if choice == "outside":  # réécrit la playlist : tes changements Spotify d'abord (5.54)
        from daily.playlist_sync import before_write
        before_write(user_id, sid)
    row = _row(user_id, sid)
    ex = jloads(row["explain"], {}) or {}
    ids = jloads(row["track_ids"], [])
    if inside not in ids:
        raise LookupError("Ce titre n'est plus dans la playlist")
    seed = (_seed_ids(ex) or [None])[0]
    now = now_iso()

    def remember(w, l):
        execute("""INSERT INTO duels (user_id, playlist_id, seed_id, winner, loser, decided_at) VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT DO NOTHING""", (user_id, sid, seed, w, l, now))

    if choice == "inside":
        remember(inside, outside)
        ex["duel_out"] = sorted(set(ex.get("duel_out") or []) | {outside})
        execute("UPDATE managed_playlists SET explain = ?, updated_at = ? WHERE spotify_id = ?", (jdumps(ex), now, sid))
        return {"changed": False}
    if choice == "none":
        remember("", inside)
        remember("", outside)
        ex["duel_out"] = sorted(set(ex.get("duel_out") or []) | {outside})
        execute("UPDATE managed_playlists SET explain = ?, updated_at = ? WHERE spotify_id = ?", (jdumps(ex), now, sid))
        r = remove_from_playlist(user_id, sid, inside, "today")
        return {"changed": True, "replacement": r.get("replacement"), "removed": inside}
    # Le candidat gagne : il prend la place, tout de suite
    remember(outside, inside)
    params = merged(settings_get(user_id).get("engine"))
    catalog = cached_catalog(user_id, params)
    tracks = catalog["tracks"]
    new_ids = [outside if t == inside else t for t in ids]
    Spotify(get_valid_token(user_id)).replace_items(sid, new_ids)
    explain = ex.get("explain") or {}
    explain.pop(inside, None)
    t = tracks.get(outside) or {}
    explain[outside] = {"cat": t.get("_cat") or "familiar", "reason": "choisi en duel", "why": ["Choisi par toi"]}
    mix = {c: 0 for c in CATEGORIES}
    for x in new_ids:
        c = (explain.get(x) or {}).get("cat")
        if c in mix:
            mix[c] += 1
    known = [x for x in new_ids if x in tracks]
    ex.update({"explain": explain, "mix": mix, "families": family_mix(known, tracks),
               "removed": sorted(set(ex.get("removed") or []) | {inside})})
    dur = sum((tracks[x].get("duration_ms") or 200000) for x in known)
    execute("UPDATE managed_playlists SET track_ids = ?, explain = ?, duration_ms = ?, updated_at = ? WHERE spotify_id = ?",
            (jdumps(new_ids), jdumps(ex), dur, now, sid))
    execute("DELETE FROM proposals WHERE user_id = ? AND playlist_id = ? AND track_id = ? AND day = ?",
            (user_id, sid, inside, row["day"]))
    executemany("""INSERT INTO proposals (user_id, playlist_id, track_id, day, proposed_at, category, position, context)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
                [(user_id, sid, outside, row["day"], now, explain[outside]["cat"], new_ids.index(outside), row["context"])])
    return {"changed": True, "replacement": outside, "removed": inside}


def learned(user_id: str) -> list:
    """Duels passés, pour le moteur : [(seed_id, gagnant, perdant)]."""
    try:
        return [(r["seed_id"], r["winner"], r["loser"]) for r in fetchall(
            "SELECT seed_id, winner, loser FROM duels WHERE user_id = ?", (user_id,))]
    except Exception:
        return []
