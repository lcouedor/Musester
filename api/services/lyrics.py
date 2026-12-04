"""Paroles via lrclib.net (gratuit, sans clé) + détection de la langue chantée.

lrclib indique aussi explicitement les morceaux instrumentaux — un fait
mesuré, bien plus fiable que la mémoire du LLM pour la dimension « paroles ».
"""
import logging
import re
import threading
import time

import requests
from langdetect import DetectorFactory, LangDetectException, detect

logger = logging.getLogger(__name__)

URL = "https://lrclib.net/api/get"
_session = requests.Session()
_session.headers["User-Agent"] = "Musester (personal playlist app)"

DetectorFactory.seed = 0
_detect_lock = threading.Lock()  # langdetect n'est pas thread-safe


def _clean_title(title: str) -> str:
    """« Love & War (feat. X) », « God Willing - from "Project Hail Mary" »,
    « Numb - Remastered » → le titre nu, tel que lrclib le connaît."""
    t = re.sub(r"\s*(\(|\[| - ).*$", "", title or "").strip()
    return t or title


def _ask(params: dict):
    """→ réponse JSON, None si introuvable (404), ou lève en cas d'échec
    passager (après 3 essais : lrclib coupe souvent sous la charge)."""
    last = None
    for attempt in range(3):
        try:
            r = _session.get(URL, params=params, timeout=10)
            if r.status_code == 404:
                return None
            if r.status_code == 200:
                return r.json()
            last = f"HTTP {r.status_code}"
        except Exception as e:
            last = str(e)
        time.sleep(0.8 * (attempt + 1))
    raise RuntimeError(last)


def get_lyrics(artist: str, title: str, album: str = None, duration_s: int = None) -> dict:
    """{'found': bool, 'instrumental': bool|None, 'text': str|None,
    'error': bool} — error : lrclib n'a pas répondu, à réessayer plus tard
    (un titre introuvable, lui, est une réponse)."""
    tries = []
    if album or duration_s:
        tries.append({"artist_name": artist, "track_name": title,
                      **({"album_name": album} if album else {}), **({"duration": duration_s} if duration_s else {})})
    tries.append({"artist_name": artist, "track_name": title})
    if _clean_title(title) != title:
        tries.append({"artist_name": artist, "track_name": _clean_title(title)})
    failed = False
    for params in tries:
        try:
            data = _ask(params)
        except Exception as e:
            logger.debug("lrclib failed for '%s - %s': %s", artist, title, e)
            failed = True
            continue
        if data is None:
            continue
        if data.get("instrumental"):
            return {"found": True, "instrumental": True, "text": None, "error": False}
        if data.get("plainLyrics"):
            return {"found": True, "instrumental": False, "text": data["plainLyrics"], "error": False}
    return {"found": False, "instrumental": None, "text": None, "error": failed}


def detect_language(text: str):
    if not text or len(text.strip()) < 20:
        return None
    try:
        with _detect_lock:
            return detect(text)
    except LangDetectException:
        return None
