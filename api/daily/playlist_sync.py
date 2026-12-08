"""Ce que tu changes toi-même dans Spotify, relu par l'app (5.54).

L'app écrivait ses playlists sans jamais les relire : un titre ajouté à la
main dans Spotify était effacé à la réécriture suivante (Refaire, retrait
d'un titre, duel). Avant chaque réécriture, et à chaque collecte horaire, on
compare la version Spotify à celle de l'app :
- un titre que tu as ajouté est gardé, marqué comme ton choix (il reste
  à un « Refaire »), stocké et analysé ;
- un titre que tu as retiré l'est aussi dans l'app et n'y revient pas,
  comme un retrait depuis l'app.
"""
import logging
import threading

from db import fetchall, fetchone, execute, executemany
from services.spotify import SpotifyError
from util import jloads, jdumps, now_iso

logger = logging.getLogger(__name__)

WHY = "Ajouté par toi dans Spotify"


def read_ids(sp, sid: str):
    """Titres de la playlist sur Spotify, dans l'ordre ; None si illisible
    (jamais conclure à des retraits sur une lecture ratée)."""
    for path in (f"/playlists/{sid}/items", f"/playlists/{sid}/tracks"):
        try:
            out = []
            for it in sp._pages(path, {"limit": 100}):
                t = (it or {}).get("item") or (it or {}).get("track") or {}
                if t.get("id") and t.get("type", "track") == "track" and not t.get("is_local"):
                    out.append(t["id"])
            return out
        except SpotifyError as e:
            if e.status in (404, 405) and path.endswith("/items"):
                continue
            logger.info("playlist read %s failed: %s", sid, e)
            return None
    return None


def _store_missing(sp, ids: list) -> list:
    """Titres inconnus de la base : récupérés sur Spotify et enregistrés."""
    if not ids:
        return []
    ph = ",".join("?" * len(ids))
    have = {r["id"] for r in fetchall(f"SELECT id FROM tracks WHERE id IN ({ph})", ids)}
    missing = [t for t in ids if t not in have]
    if missing:
        from ingest.library import store_tracks
        try:
            store_tracks([t for t in sp.tracks(missing) if t and t.get("album")])
        except SpotifyError as e:
            logger.warning("store added tracks failed: %s", e)
    return missing


def _analyse_later(ids: list):
    def go():
        try:
            from ingest.scene_fill import analyse
            analyse(ids)
        except Exception as e:
            logger.warning("added tracks analysis failed: %s", e)
    if ids:
        threading.Thread(target=go, daemon=True, name="added-analyse").start()


def pull(user_id: str, sp, sid: str, analyse_now: bool = False) -> dict:
    """Aligne la playlist de l'app sur sa version Spotify. → {"added", "removed"}."""
    row = fetchone("""SELECT * FROM managed_playlists WHERE spotify_id = ? AND user_id = ?
                      AND status IN ('active', 'kept')""", (sid, user_id))
    if not row:
        return {}
    remote = read_ids(sp, sid)
    mine = jloads(row["track_ids"], []) or []
    if remote is None or remote == mine:
        return {}
    have, there = set(mine), set(remote)
    added = [t for t in dict.fromkeys(remote) if t not in have]
    removed = [t for t in mine if t not in there]
    if not added and not removed:  # ordre changé seulement : on garde le tien
        execute("UPDATE managed_playlists SET track_ids = ?, updated_at = ? WHERE spotify_id = ?",
                (jdumps(remote), now_iso(), sid))
        return {}
    ex = jloads(row["explain"], {}) or {}
    explain = ex.get("explain") or {}
    liked = {r["track_id"] for r in fetchall(
        f"SELECT track_id FROM library WHERE user_id = ? AND removed_at IS NULL AND track_id IN "
        f"({','.join('?' * len(added))})", [user_id, *added])} if added else set()
    for t in added:
        explain[t] = {"cat": "familiar" if t in liked else "heard", "why": [WHY], "reason": "ajout"}
    for t in removed:
        explain.pop(t, None)
    ex["explain"] = explain
    ex["user_added"] = [t for t in dict.fromkeys((ex.get("user_added") or []) + added) if t in there]
    ex["removed"] = sorted((set(ex.get("removed") or []) | set(removed)) - set(added))
    new_missing = _store_missing(sp, added)
    ph = ",".join("?" * len(remote))
    dur = sum((r["duration_ms"] or 200000) for r in fetchall(
        f"SELECT duration_ms FROM tracks WHERE id IN ({ph})", remote)) if remote else 0
    execute("UPDATE managed_playlists SET track_ids = ?, explain = ?, duration_ms = ?, updated_at = ? "
            "WHERE spotify_id = ?", (jdumps(remote), jdumps(ex), dur, now_iso(), sid))
    if removed:
        executemany("DELETE FROM proposals WHERE user_id = ? AND playlist_id = ? AND track_id = ?",
                    [(user_id, sid, t) for t in removed])
    # Analyse (paroles, fiche IA, scène) des titres que l'app ne connaissait pas
    todo = [t for t in added if t in set(new_missing)] + [
        r["id"] for r in fetchall(
            f"SELECT id FROM tracks WHERE id IN ({','.join('?' * len(added))}) "
            "AND id NOT IN (SELECT track_id FROM track_ai)", added)] if added else []
    todo = list(dict.fromkeys(todo))
    if todo:
        if analyse_now:
            from ingest.scene_fill import analyse
            try:
                analyse(todo)
            except Exception as e:
                logger.warning("added tracks analysis failed: %s", e)
        else:
            _analyse_later(todo)
    from engine.data import invalidate
    invalidate(user_id)
    logger.info("playlist %s: %d added, %d removed in Spotify", sid, len(added), len(removed))
    return {"added": added, "removed": removed}


def before_write(user_id: str, sid: str, sp=None) -> dict:
    """À appeler avant de réécrire une playlist : ne fait jamais échouer
    l'action demandée (Spotify injoignable → on écrit comme avant)."""
    try:
        if sp is None:
            from services.auth import get_valid_token
            from services.spotify import Spotify
            sp = Spotify(get_valid_token(user_id))
        return pull(user_id, sp, sid)
    except Exception as e:
        logger.warning("playlist pull %s failed: %s", sid, e)
        return {}


def keep_user_added(tracks: list, ex: dict, alive=None) -> list:
    """Une recomposition (Refaire) garde les titres que tu as ajoutés à la
    main, à leur place d'avant autant que possible."""
    mine = [t for t in (ex.get("user_added") or []) if t not in tracks and (alive is None or t in alive)]
    if not mine:
        return tracks
    old = ex.get("_order") or []
    out = list(tracks)
    for t in mine:
        i = old.index(t) if t in old else len(out)
        out.insert(min(i, len(out)), t)
    return out


def pull_all(user_id: str, sp) -> dict:
    """Toutes tes playlists en cours (collecte horaire)."""
    out = {"added": 0, "removed": 0}
    for r in fetchall("""SELECT spotify_id FROM managed_playlists WHERE user_id = ?
                         AND status IN ('active', 'kept')""", (user_id,)):
        try:
            got = pull(user_id, sp, r["spotify_id"], analyse_now=True)
        except Exception as e:
            logger.warning("playlist pull %s failed: %s", r["spotify_id"], e)
            continue
        out["added"] += len(got.get("added") or [])
        out["removed"] += len(got.get("removed") or [])
    return out
