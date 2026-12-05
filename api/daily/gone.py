"""Playlists supprimées depuis Spotify (5.29).

Supprimer une playlist dans Spotify ne la détruit pas : elle disparaît
seulement de ta bibliothèque (l'API la sert toujours, sans erreur). On compare
donc nos playlists à la liste des tiennes : celles qui n'y sont plus passent en
« gone » et disparaissent de l'app (un emplacement du jour sera recréé à la
prochaine génération). Vérifié à l'ouverture des écrans (au plus toutes les
90 s) et à chaque collecte horaire.
"""
import logging
import os
import threading
import time
from datetime import datetime, timezone

from db import fetchall, execute
from services.auth import get_valid_token
from services.spotify import Spotify
from util import now_iso

logger = logging.getLogger(__name__)

THROTTLE = 90
_last = {}
_lock = threading.Lock()


def _age_s(iso: str) -> float:
    try:
        return (datetime.now(timezone.utc) - datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ")
                .replace(tzinfo=timezone.utc)).total_seconds()
    except Exception:
        return 1e9


def check(user_id: str, force: bool = False, sp=None) -> int:
    """→ nombre de playlists passées en « gone ». Ne fait rien si la liste
    Spotify n'a pas pu être lue (jamais tout marquer par erreur)."""
    if os.getenv("MUSESTER_TESTING") and sp is None:
        return 0
    with _lock:
        if not force and time.time() - _last.get(user_id, 0) < THROTTLE:
            return 0
        _last[user_id] = time.time()
    rows = fetchall("""SELECT spotify_id, created_at FROM managed_playlists
                       WHERE user_id = ? AND status IN ('active', 'kept', 'free')""", (user_id,))
    if not rows:
        return 0
    try:
        sp = sp or Spotify(get_valid_token(user_id))
        mine = {p["id"] for p in sp._pages("/me/playlists", {"limit": 50}) if p and p.get("id")}
    except Exception as e:
        logger.warning("playlist check failed: %s", e)
        return 0
    if not mine:
        return 0
    # Une playlist toute juste créée peut tarder à apparaître dans la liste
    gone = [r["spotify_id"] for r in rows if r["spotify_id"] not in mine and _age_s(r["created_at"]) > 300]
    for sid in gone:
        execute("UPDATE managed_playlists SET status = 'gone', deleted_at = ? WHERE spotify_id = ?", (now_iso(), sid))
    if gone:
        logger.info("playlists supprimées dans Spotify : %d", len(gone))
    return len(gone)
