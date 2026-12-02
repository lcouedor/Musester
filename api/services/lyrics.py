"""Paroles via lrclib.net (gratuit, sans clé) + détection de la langue chantée.

lrclib indique aussi explicitement les morceaux instrumentaux — un fait
mesuré, bien plus fiable que la mémoire du LLM pour la dimension « paroles ».
"""
import logging
import threading

import requests
from langdetect import DetectorFactory, LangDetectException, detect

logger = logging.getLogger(__name__)

URL = "https://lrclib.net/api/get"
SEARCH_URL = "https://lrclib.net/api/search"
_session = requests.Session()
_session.headers["User-Agent"] = "Musester (personal playlist app)"

DetectorFactory.seed = 0
_detect_lock = threading.Lock()  # langdetect n'est pas thread-safe


def get_lyrics(artist: str, title: str, album: str = None, duration_s: int = None) -> dict:
    """{'found': bool, 'instrumental': bool|None, 'text': str|None}"""
    params = {"artist_name": artist, "track_name": title}
    if album:
        params["album_name"] = album
    if duration_s:
        params["duration"] = duration_s
    try:
        r = _session.get(URL, params=params, timeout=8)
        if r.status_code == 404 and (album or duration_s):
            r = _session.get(URL, params={"artist_name": artist, "track_name": title}, timeout=8)
        if r.status_code != 200:
            return {"found": False, "instrumental": None, "text": None}
        data = r.json()
        if data.get("instrumental"):
            return {"found": True, "instrumental": True, "text": None}
        return {"found": True, "instrumental": False, "text": data.get("plainLyrics") or None}
    except Exception as e:
        logger.debug("lrclib failed for '%s - %s': %s", artist, title, e)
        return {"found": False, "instrumental": None, "text": None}


def detect_language(text: str):
    if not text or len(text.strip()) < 20:
        return None
    try:
        with _detect_lock:
            return detect(text)
    except LangDetectException:
        return None
