"""Réparations ponctuelles des données déjà enregistrées (5.21).

Chaque réparation ne tourne qu'une fois (drapeau dans user_state, utilisateur
« _system ») ; elles sont lancées au démarrage, en arrière-plan.
"""
import logging
from datetime import datetime

from db import fetchall, execute, executemany
from engine import audio as AU
from util import jdumps, jloads, state_get, state_set

logger = logging.getLogger(__name__)
SYSTEM = "_system"


def _ts(s):
    try:
        return datetime.fromisoformat((s or "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def sound_slot_corrections() -> int:
    """« Pas ici » sur une playlist « Autour de » écrivait une correction sur
    l'emplacement (sound1…), qui change de titre de départ chaque jour, et
    marquait la fiche du titre comme vérifiée. On efface les deux."""
    rows = fetchall("SELECT user_id, track_id, updated_at FROM feature_overrides WHERE feature LIKE ?", ("ctx:sound%",))
    for r in rows:
        for rv in fetchall("SELECT reviewed_at FROM track_reviews WHERE user_id = ? AND track_id = ?",
                           (r["user_id"], r["track_id"])):
            a, b = _ts(rv["reviewed_at"]), _ts(r["updated_at"])
            if a and b and abs(a - b) < 15:  # vérifiée au même moment : par ce « pas ici »
                execute("DELETE FROM track_reviews WHERE user_id = ? AND track_id = ?", (r["user_id"], r["track_id"]))
    execute("DELETE FROM feature_overrides WHERE feature LIKE ?", ("ctx:sound%",))
    return len(rows)


def dance_arbitrations() -> int:
    """La danse « entendue » est recalculée (seuils par quantiles) : les
    réponses déjà données sont recomparées à la nouvelle valeur, pour que la
    calibration juge l'écoute sur ce qu'elle dit maintenant."""
    rows = fetchall("""SELECT a.user_id, a.track_id, x.features FROM arbitrations a
                       JOIN audio_analysis x ON x.track_id = a.track_id AND x.status = 'ok'
                       WHERE a.feature = 'danceability'""")
    executemany("UPDATE arbitrations SET audio_value = ? WHERE user_id = ? AND track_id = ? AND feature = 'danceability'",
                [(jdumps(AU.derive(jloads(r["features"], {}) or {}).get("danceability")), r["user_id"], r["track_id"])
                 for r in rows])
    return len(rows)


def discovery_duplicates() -> int:
    from ingest.discovery import dedupe
    return sum(dedupe(r["user_id"]) for r in fetchall("SELECT DISTINCT user_id FROM discovery"))


REPAIRS = [("5.21-sound-slots", sound_slot_corrections), ("5.21-dance", dance_arbitrations),
           ("5.21-discovery-dups", discovery_duplicates)]


def run_all():
    for key, fn in REPAIRS:
        try:
            if state_get(SYSTEM, "repair:" + key):
                continue
            n = fn()
            state_set(SYSTEM, "repair:" + key, {"done": True, "n": n})
            logger.info("réparation %s : %s", key, n)
        except Exception:
            logger.exception("réparation %s échouée", key)
