"""Synchronisation des données Spotify de l'utilisateur vers la base.

Tout est idempotent (upserts) et reprenable : relancer après une coupure ne
duplique rien.
"""
import logging

from db import executemany, fetchall, execute, fetchone
from services.spotify import Spotify, SpotifyError
from util import now_iso, jdumps, state_get, state_set, parse_iso

logger = logging.getLogger(__name__)

TRACK_UPSERT = """
INSERT INTO tracks (id, name, artist_ids, artist_names, album_id, album_name, album_type,
                    release_date, duration_ms, explicit, isrc, popularity, track_number, cover_url, updated_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (id) DO UPDATE SET
    name = excluded.name, artist_ids = excluded.artist_ids, artist_names = excluded.artist_names,
    album_id = COALESCE(excluded.album_id, tracks.album_id),
    album_name = COALESCE(excluded.album_name, tracks.album_name),
    album_type = COALESCE(excluded.album_type, tracks.album_type),
    release_date = COALESCE(excluded.release_date, tracks.release_date),
    duration_ms = excluded.duration_ms, explicit = excluded.explicit,
    isrc = COALESCE(excluded.isrc, tracks.isrc),
    popularity = COALESCE(excluded.popularity, tracks.popularity),
    track_number = COALESCE(excluded.track_number, tracks.track_number),
    cover_url = COALESCE(excluded.cover_url, tracks.cover_url),
    updated_at = excluded.updated_at
"""

ARTIST_STUB = """INSERT INTO artists (id, name) VALUES (?, ?)
                 ON CONFLICT (id) DO NOTHING"""


def track_row(t: dict, album: dict = None) -> tuple:
    album = t.get("album") or album or {}
    images = album.get("images") or []
    return (
        t["id"], t.get("name") or "?",
        jdumps([a.get("id") for a in t.get("artists", []) if a.get("id")]),
        jdumps([a.get("name") for a in t.get("artists", [])]),
        album.get("id"), album.get("name"), album.get("album_type"), album.get("release_date"),
        t.get("duration_ms"), 1 if t.get("explicit") else 0,
        (t.get("external_ids") or {}).get("isrc"), t.get("popularity"), t.get("track_number"),
        images[0]["url"] if images else None, now_iso(),
    )


def _artist_stubs(tracks: list) -> list:
    seen = {}
    for t in tracks:
        for a in t.get("artists", []):
            if a.get("id"):
                seen[a["id"]] = a.get("name") or "?"
    return list(seen.items())


def store_tracks(tracks: list, album: dict = None):
    tracks = [t for t in tracks if t and t.get("id")]
    executemany(TRACK_UPSERT, [track_row(t, album) for t in tracks])
    executemany(ARTIST_STUB, _artist_stubs(tracks))


# ------------------------------------------------------------------ likes
def sync_likes(sp: Spotify, user_id: str, full: bool, job=None) -> dict:
    known = {r["track_id"]: r["added_at"] for r in
             fetchall("SELECT track_id, added_at FROM library WHERE user_id = ? AND removed_at IS NULL", (user_id,))}
    total = sp.saved_tracks_total()
    seen, batch, new = set(), [], 0

    def stop(tid, added):
        # Sync incrémental : la liste est triée par date d'ajout décroissante,
        # dès qu'on retombe sur un like connu on peut s'arrêter.
        return not full and tid in known

    def flush():
        nonlocal batch
        if not batch:
            return
        store_tracks([i["track"] for i in batch])
        executemany("""INSERT INTO library (user_id, track_id, added_at, removed_at) VALUES (?, ?, ?, NULL)
                       ON CONFLICT (user_id, track_id) DO UPDATE SET added_at = excluded.added_at, removed_at = NULL""",
                    [(user_id, i["track"]["id"], i["added_at"]) for i in batch])
        batch = []

    for item in sp.saved_tracks(stop_at_known=stop):
        tid = item["track"]["id"]
        if tid in seen:
            continue
        seen.add(tid)
        if tid not in known:
            new += 1
        batch.append(item)
        if len(batch) >= 200:
            flush()
            if job:
                job.update(f"Likes : {len(seen)}/{total}", {"step": "likes", "done": len(seen), "total": total})
    flush()

    removed = 0
    if full and seen:
        gone = [tid for tid in known if tid not in seen]
        executemany("UPDATE library SET removed_at = ? WHERE user_id = ? AND track_id = ?",
                    [(now_iso(), user_id, tid) for tid in gone])
        removed = len(gone)
        state_set(user_id, "last_full_likes_sync", now_iso())
    return {"new": new, "removed": removed, "total": total}


# --------------------------------------------------------- albums/artistes
def sync_saved_albums(sp: Spotify, user_id: str):
    rows, n = [], 0
    for item in sp.saved_albums():
        al = item.get("album") or {}
        if not al.get("id"):
            continue
        n += 1
        images = al.get("images") or []
        execute("""INSERT INTO albums (id, name, artist_ids, artist_names, album_type, release_date, total_tracks, cover_url, tracks_fetched)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
                   ON CONFLICT (id) DO UPDATE SET name = excluded.name, cover_url = excluded.cover_url, tracks_fetched = 1""",
                (al["id"], al.get("name"), jdumps([a["id"] for a in al.get("artists", [])]),
                 jdumps([a["name"] for a in al.get("artists", [])]), al.get("album_type"),
                 al.get("release_date"), al.get("total_tracks"), images[0]["url"] if images else None))
        tracks = (al.get("tracks") or {}).get("items") or []
        store_tracks(tracks, album=al)
        rows.append((user_id, al["id"], item.get("added_at")))
    execute("DELETE FROM saved_albums WHERE user_id = ?", (user_id,))
    executemany("INSERT INTO saved_albums (user_id, album_id, added_at) VALUES (?, ?, ?) ON CONFLICT DO NOTHING", rows)
    return n


def sync_followed(sp: Spotify, user_id: str):
    artists = list(sp.followed_artists())
    executemany("""INSERT INTO artists (id, name, genres, image_url) VALUES (?, ?, ?, ?)
                   ON CONFLICT (id) DO UPDATE SET genres = excluded.genres, image_url = excluded.image_url""",
                [(a["id"], a.get("name"), jdumps(a.get("genres") or []),
                  (a.get("images") or [{}])[0].get("url") if a.get("images") else None) for a in artists])
    execute("DELETE FROM followed_artists WHERE user_id = ?", (user_id,))
    executemany("INSERT INTO followed_artists (user_id, artist_id) VALUES (?, ?) ON CONFLICT DO NOTHING",
                [(user_id, a["id"]) for a in artists])
    return len(artists)


def sync_top(sp: Spotify, user_id: str):
    now = now_iso()
    rows = []
    for term in ("short_term", "medium_term", "long_term"):
        tr = sp.top("tracks", term)
        store_tracks(tr)
        rows += [(user_id, "track", term, t["id"], i + 1, now) for i, t in enumerate(tr) if t.get("id")]
        ar = sp.top("artists", term)
        executemany("""INSERT INTO artists (id, name, genres, image_url) VALUES (?, ?, ?, ?)
                       ON CONFLICT (id) DO UPDATE SET genres = COALESCE(excluded.genres, artists.genres)""",
                    [(a["id"], a.get("name"), jdumps(a.get("genres")) if a.get("genres") is not None else None,
                      (a.get("images") or [{}])[0].get("url") if a.get("images") else None) for a in ar])
        rows += [(user_id, "artist", term, a["id"], i + 1, now) for i, a in enumerate(ar)]
    if rows:
        execute("DELETE FROM top_items WHERE user_id = ?", (user_id,))
        executemany("""INSERT INTO top_items (user_id, kind, term, item_id, rank, fetched_at)
                       VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""", rows)
    state_set(user_id, "last_top_sync", now)
    return len(rows)


def collect_plays(sp: Spotify, user_id: str) -> int:
    """Recently Played (50 max par appel) : à appeler régulièrement, sinon on
    perd des écoutes. Dédup par (user, played_at)."""
    last = fetchone("SELECT MAX(played_at) AS m FROM plays WHERE user_id = ?", (user_id,))
    after = None
    if last and last.get("m"):
        dt = parse_iso(last["m"])
        after = int(dt.timestamp() * 1000) if dt else None
    try:
        items = sp.recently_played(after_ms=after)
    except SpotifyError as e:
        logger.warning("recently_played failed for %s: %s", user_id, e)
        return 0
    items = [i for i in items if (i.get("track") or {}).get("id")]
    if not items:
        return 0
    store_tracks([i["track"] for i in items])
    executemany("""INSERT INTO plays (user_id, played_at, track_id, context_uri) VALUES (?, ?, ?, ?)
                   ON CONFLICT DO NOTHING""",
                [(user_id, i["played_at"], i["track"]["id"], (i.get("context") or {}).get("uri")) for i in items])
    state_set(user_id, "last_plays_collect", now_iso())
    return len(items)


def _heard_missing_ids(user_id: str) -> list:
    from ingest.classify import _heard_since
    tried = set(state_get(user_id, "heard_fetch_tried", []) or [])
    return [r["track_id"] for r in fetchall("""
        SELECT track_id FROM plays WHERE user_id = ? AND played_at >= ?
        AND (ms_played IS NULL OR ms_played >= 30000)
        AND track_id NOT IN (SELECT id FROM tracks)
        GROUP BY track_id HAVING COUNT(*) >= 3 ORDER BY COUNT(*) DESC""", (user_id, _heard_since()))
        if r["track_id"] not in tried]


def heard_missing(user_id: str) -> int:
    return len(_heard_missing_ids(user_id))


def fetch_heard_tracks(sp: Spotify, user_id: str, limit: int = 300) -> int:
    """Titres écoutés souvent (≥ 3 fois en 18 mois, comme le catalogue) mais
    inconnus de la base, typiquement après l'import de l'historique complet :
    leurs infos, par lots (la collecte horaire reprend où on s'est arrêté).
    Un titre que Spotify ne rend pas n'est pas redemandé."""
    ids = _heard_missing_ids(user_id)[:limit]
    if not ids:
        return 0
    tried = set(state_get(user_id, "heard_fetch_tried", []) or [])
    n = 0
    # Par lots de 100, enregistrés au fur et à mesure (une coupure ne perd rien)
    for i in range(0, len(ids), 100):
        chunk = ids[i:i + 100]
        got = sp.tracks(chunk)
        # Titre relié (autre édition servie à sa place) : gardé aussi sous l'id écouté
        extra = [dict(t, id=t["linked_from"]["id"]) for t in got if (t.get("linked_from") or {}).get("id")]
        store_tracks(got + extra)
        tried |= set(chunk)
        state_set(user_id, "heard_fetch_tried", sorted(tried))
        n += len(got)
    return n


def fetch_artist_details(sp: Spotify, limit: int = 2000, job=None) -> int:
    """Genres + image des artistes encore à l'état de stub (artistes des
    morceaux likés en priorité)."""
    rows = fetchall("""SELECT id FROM artists WHERE fetched_at IS NULL LIMIT ?""", (limit,))
    ids = [r["id"] for r in rows]
    done = 0
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        try:
            arts = sp.artists(chunk)
        except SpotifyError as e:
            logger.warning("artists fetch failed: %s", e)
            break
        now = now_iso()
        got = {a["id"] for a in arts if a and a.get("id")}
        executemany("""UPDATE artists SET name = ?, genres = ?, image_url = ?, fetched_at = ? WHERE id = ?""",
                    [(a.get("name"), jdumps(a.get("genres") or []),
                      (a.get("images") or [{}])[0].get("url") if a.get("images") else None, now, a["id"])
                     for a in arts if a and a.get("id")])
        executemany("UPDATE artists SET fetched_at = ? WHERE id = ?", [(now, x) for x in chunk if x not in got])
        done += len(chunk)
        if job:
            job.update(f"Artistes : {done}/{len(ids)}", {"step": "artists", "done": done, "total": len(ids)})
    return done
