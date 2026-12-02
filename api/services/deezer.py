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


def _get(path: str, **params):
    for attempt in range(4):
        _throttle()
        try:
            r = _session.get(API + path, params=params or None, timeout=10)
            data = r.json()
        except Exception as e:
            logger.debug("Deezer %s failed: %s", path, e)
            time.sleep(1 + attempt)
            continue
        if isinstance(data, dict) and data.get("error"):
            code = data["error"].get("code")
            if code == 4:  # quota
                time.sleep(2 + attempt * 2)
                continue
            return None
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


def track(deezer_track_id):
    return _get(f"/track/{deezer_track_id}")
