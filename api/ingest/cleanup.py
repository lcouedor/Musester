"""Ménage automatique de la base (5.24).

Lancé par la collecte horaire, au plus une fois par jour. Ne touche qu'à ce
qui est vraiment daté ou ne sert plus à rien ; jamais aux écoutes, aux likes,
à tes corrections, à tes règles, ni aux découvertes que tu as refusées (elles
évitent de te les reproposer).

- tâches terminées depuis 30 jours ;
- questions du matin de plus de 14 jours (refaites chaque jour) ;
- générations de plus d'un an (l'historique en affiche bien moins) ;
- playlists disparues, expirées ou supprimées depuis 6 mois ;
- propositions de plus de 2 ans (la répétition et la fatigue regardent les
  dernières semaines) ;
- skips de plus d'un an ;
- candidats de l'exploration nocturne écartés ou jamais repris depuis 3 mois
  (les « ajoutés » restent : ils relient les artistes d'une même scène) ;
- découvertes en double depuis 30 jours, et découvertes ajoutées il y a plus
  de 2 ans, jamais écoutées ni aimées ;
- puis tout ce qui n'est plus rattaché à rien : titres (et leurs fiches IA,
  enrichissements, analyses audio), artistes (et leurs proches), albums.
"""
import logging
import time
from datetime import date, datetime, timedelta, timezone

from db import fetchall, execute
from util import jloads, now_iso, state_get, state_set, days_since

logger = logging.getLogger(__name__)

SYSTEM_USER = "_system"


def _ago(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _day_ago(days: int) -> str:
    return (date.today() - timedelta(days=days)).isoformat()


def _delete_ids(table: str, col: str, ids: list) -> int:
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        execute(f"DELETE FROM {table} WHERE {col} IN ({','.join('?' * len(chunk))})", chunk)
    return len(ids)


def _referenced_tracks() -> set:
    ref = set()
    for sql in ("SELECT track_id AS t FROM library",
                "SELECT track_id AS t FROM discovery",
                "SELECT DISTINCT track_id AS t FROM plays",
                "SELECT DISTINCT track_id AS t FROM proposals",
                "SELECT DISTINCT track_id AS t FROM skips",
                "SELECT DISTINCT track_id AS t FROM feature_overrides",
                "SELECT DISTINCT track_id AS t FROM arbitrations",
                "SELECT DISTINCT track_id AS t FROM track_reviews",
                "SELECT winner AS t FROM duels UNION SELECT loser FROM duels UNION SELECT seed_id FROM duels",
                "SELECT item_id AS t FROM priorities WHERE scope = 'track'",
                "SELECT item_id AS t FROM top_items WHERE kind = 'track'",
                "SELECT track_id AS t FROM crawl_candidates WHERE track_id IS NOT NULL"):
        ref |= {r["t"] for r in fetchall(sql) if r["t"]}
    for r in fetchall("SELECT track_ids, explain FROM managed_playlists"):
        ref |= set(jloads(r["track_ids"], []) or [])
        seed = (jloads(r["explain"], {}) or {}).get("seed_id")
        if seed:
            ref.add(seed)
    for r in fetchall("SELECT value FROM user_state WHERE key = 'radio'"):
        st = jloads(r["value"], {}) or {}
        for k in ("played", "ahead", "reserve", "skipped"):
            ref |= set(st.get(k) or [])
        for k in ("seed", "current"):
            if st.get(k):
                ref.add(st[k])
    return ref


def run(force: bool = False) -> dict:
    last = state_get(SYSTEM_USER, "last_cleanup")
    if not force and last and days_since(last) < 1:
        return {"skipped": True}
    out = {}
    out["jobs"] = execute("DELETE FROM jobs WHERE status != 'running' AND updated_at < ?",
                          (time.time() - 30 * 86400,))
    out["questions"] = execute("DELETE FROM daily_questions WHERE day < ?", (_day_ago(14),))
    out["generations"] = execute("DELETE FROM generations WHERE created_at < ?", (_ago(365),))
    out["playlists"] = execute("""DELETE FROM managed_playlists WHERE status IN ('gone', 'expired', 'deleted')
                                  AND COALESCE(deleted_at, updated_at) < ?""", (_ago(180),))
    out["proposals"] = execute("DELETE FROM proposals WHERE day < ?", (_day_ago(730),))
    out["skips"] = execute("DELETE FROM skips WHERE at < ?", (_ago(365),))
    out["crawl"] = execute("""DELETE FROM crawl_candidates WHERE status IN ('skip', 'new')
                              AND created_at < ?""", (_ago(90),))
    out["duplicates"] = execute("""DELETE FROM discovery WHERE status = 'duplicate'
                                   AND COALESCE(status_at, added_at) < ?""", (_ago(30),))
    out["stale_discoveries"] = execute("""
        DELETE FROM discovery WHERE status IN ('active', 'resting') AND added_at < ?
        AND NOT EXISTS (SELECT 1 FROM plays p WHERE p.user_id = discovery.user_id AND p.track_id = discovery.track_id)
        AND NOT EXISTS (SELECT 1 FROM library l WHERE l.user_id = discovery.user_id AND l.track_id = discovery.track_id)""",
                                       (_ago(730),))

    # Ce qui n'est plus rattaché à rien (titres récents épargnés : un titre
    # peut être enregistré juste avant d'être ajouté au pool)
    ref = _referenced_tracks()
    old = {r["id"] for r in fetchall("SELECT id FROM tracks WHERE updated_at IS NULL OR updated_at < ?",
                                     (_ago(30),))}
    orphans = sorted(old - ref)
    for table in ("track_ai", "track_enrich", "audio_analysis"):
        _delete_ids(table, "track_id", orphans)
    out["tracks"] = _delete_ids("tracks", "id", orphans)

    used_artists, used_albums = set(), set()
    for r in fetchall("SELECT artist_ids, album_id FROM tracks"):
        used_artists |= set(jloads(r["artist_ids"], []) or [])
        if r["album_id"]:
            used_albums.add(r["album_id"])
    used_artists |= {r["a"] for r in fetchall("SELECT artist_id AS a FROM followed_artists")}
    used_artists |= {r["a"] for r in fetchall("SELECT item_id AS a FROM priorities WHERE scope = 'artist'")}
    used_artists |= {r["a"] for r in fetchall("SELECT item_id AS a FROM top_items WHERE kind = 'artist'")}
    gone = sorted({r["id"] for r in fetchall("SELECT id FROM artists")} - used_artists)
    _delete_ids("artist_related", "artist_id", gone)
    out["artists"] = _delete_ids("artists", "id", gone)
    used_albums |= {r["a"] for r in fetchall("SELECT album_id AS a FROM saved_albums")}
    used_albums |= {r["a"] for r in fetchall("SELECT item_id AS a FROM priorities WHERE scope = 'album'")}
    gone = sorted({r["id"] for r in fetchall("SELECT id FROM albums")} - used_albums)
    out["albums"] = _delete_ids("albums", "id", gone)

    state_set(SYSTEM_USER, "last_cleanup", now_iso())
    out = {k: v for k, v in out.items() if v}
    if out:
        logger.info("cleanup: %s", out)
    return out
