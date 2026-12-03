"""API publique Deezer (sans clé) — signaux mesurés et découverte.

Remplace Last.fm (dont l'API exige désormais un abonnement Pro) et les
endpoints Spotify retirés en Development Mode :
- correspondance exacte Spotify ↔ Deezer par ISRC ;
- BPM réel quand Deezer le connaît (0 = inconnu → jamais inventé), gain
  (volume perçu, dB), rang (popularité) ;
- genres de l'album ;
- artistes similaires (remplace Related Artists) et top titres d'un artiste
  (remplace Artist Top Tracks).
Limite Deezer : 50 requêtes / 5 s — on reste sous 8/s.
"""
import logging
import threading
import time

import requests

logger = logging.getLogger(__name__)

API = "https://api.deezer.com"
_session = requests.Session()
_lock = threading.Lock()
_calls = []
_MAX_PER_5S = 40


def _throttle():
    while True:
        with _lock:
            now = time.time()
            while _calls and now - _calls[0] > 5:
                _calls.pop(0)
            if len(_calls) < _MAX_PER_5S:
                _calls.append(now)
                return
            wait = 5 - (now - _calls[0]) + 0.05
        time.sleep(max(0.05, wait))


_fail = {"n": 0, "until": 0.0}
stats = {"calls": 0, "errors": 0, "quota": 0, "skipped": 0}


def available() -> bool:
    return time.time() >= _fail["until"]


def _record(ok: bool):
    with _lock:
        if ok:
            _fail["n"] = 0
        else:
            _fail["n"] += 1
            stats["errors"] += 1
            if _fail["n"] >= 8:
                # Coupe-circuit : Deezer sature (quota partagé sur l'IP du
                # serveur) → on s'en passe 10 min plutôt que de tout ralentir.
                _fail["until"] = time.time() + 600
                _fail["n"] = 0
                logger.warning("Deezer indisponible — pause de 10 min")


def _get(path: str, **params):
    if not available():
        stats["skipped"] += 1
        return None
    for attempt in range(2):
        _throttle()
        stats["calls"] += 1
        try:
            r = _session.get(API + path, params=params or None, timeout=6)
            data = r.json()
        except Exception as e:
            logger.debug("Deezer %s failed: %s", path, e)
            _record(False)
            continue
        if isinstance(data, dict) and data.get("error"):
            code = data["error"].get("code")
            if code == 4:  # quota
                stats["quota"] += 1
                _record(False)
                time.sleep(1)
                continue
            _record(True)
            return None  # introuvable : pas une panne
        _record(True)
        return data
    return None


def track_by_isrc(isrc: str):
    if not isrc:
        return None
    return _get(f"/track/isrc:{isrc}")


def search_track(artist: str, title: str):
    data = _get("/search", q=f'artist:"{artist}" track:"{title}"', limit=5)
    return (data or {}).get("data") or []


_album_cache = {}


def album_genres(album_id) -> list:
    if not album_id:
        return []
    if album_id in _album_cache:
        return _album_cache[album_id]
    data = _get(f"/album/{album_id}") or {}
    genres = [g["name"] for g in (data.get("genres") or {}).get("data", []) if g.get("name")]
    if len(_album_cache) > 5000:
        _album_cache.clear()
    _album_cache[album_id] = genres
    return genres


def search_artist(name: str):
    data = _get("/search/artist", q=name, limit=5)
    return (data or {}).get("data") or []


def related_artists(deezer_artist_id, limit: int = 20) -> list:
    data = _get(f"/artist/{deezer_artist_id}/related", limit=limit)
    return (data or {}).get("data") or []


def artist_top(deezer_artist_id, limit: int = 10) -> list:
    data = _get(f"/artist/{deezer_artist_id}/top", limit=limit)
    return (data or {}).get("data") or []


def artist_radio(deezer_artist_id, limit: int = 50) -> list:
    """Radio d'artiste Deezer : ses titres et ceux de ses voisins proches."""
    data = _get(f"/artist/{deezer_artist_id}/radio", limit=limit)
    return (data or {}).get("data") or []


def track(deezer_track_id):
    return _get(f"/track/{deezer_track_id}")
