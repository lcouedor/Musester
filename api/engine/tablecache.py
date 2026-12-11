"""Copies en mémoire des tables relues en entier à chaque chargement du
catalogue (5.59).

Neon facture (et en offre gratuite plafonne à 5 Go / mois) ce qui sort de la
base. Le catalogue relisait à chaque fois les ~4 500 analyses audio (3,3 Mo)
et l'index des scènes les ~43 000 liens d'artistes proches (1,5 Mo), soit
~5 Mo par chargement, plusieurs fois par création. Ces tables changent
rarement : on garde une copie et on ne relit que ce qui a changé.

- analyses audio : relecture des seules lignes analysées depuis la dernière
  fois (analyzed_at), plus une empreinte (nombre de lignes) pour voir une
  suppression ;
- liens d'artistes : pas de date de mise à jour, donc une empreinte calculée
  par la base (nombre + somme des rangs, quelques octets) ; relue en entier
  seulement quand elle change.

Désactivé pendant les tests (la base y est recréée à chaque test).
"""
import os
import threading

from db import fetchall, fetchone

_LOCK = threading.Lock()
_AUDIO = {"rows": {}, "stamp": None, "n": None}
_REL = {"sig": None, "rows": None}


def _off() -> bool:
    return bool(os.getenv("MUSESTER_TESTING")) and not _FORCE["on"]


_FORCE = {"on": False}  # les tests de ce module l'activent


def audio_rows() -> dict:
    """{track_id: (features, embedding)} des analyses réussies."""
    if _off():
        return {r["track_id"]: (r["features"], r["embedding"]) for r in fetchall(
            "SELECT track_id, features, embedding FROM audio_analysis WHERE status = 'ok'")}
    with _LOCK:
        sig = fetchone("SELECT COUNT(*) AS n, MAX(analyzed_at) AS m FROM audio_analysis") or {}
        if _AUDIO["stamp"] is None or sig.get("n") < (_AUDIO["n"] or 0):
            rows = fetchall("SELECT track_id, status, features, embedding FROM audio_analysis")
            _AUDIO["rows"] = {}
        elif sig.get("m") != _AUDIO["stamp"] or sig.get("n") != _AUDIO["n"]:
            rows = fetchall("""SELECT track_id, status, features, embedding FROM audio_analysis
                               WHERE analyzed_at >= ?""", (_AUDIO["stamp"],))
        else:
            rows = []
        for r in rows:
            if r["status"] == "ok":
                _AUDIO["rows"][r["track_id"]] = (r["features"], r["embedding"])
            else:
                _AUDIO["rows"].pop(r["track_id"], None)
        _AUDIO["stamp"], _AUDIO["n"] = sig.get("m"), sig.get("n")
        return dict(_AUDIO["rows"])


def related_rows() -> list:
    """[(artist_id, rel_norm, rank)] des proches Deezer (hors « ai: »)."""
    sql = "SELECT artist_id, rel_norm, rank FROM artist_related WHERE rel_dz NOT LIKE ?"
    if _off():
        return [(r["artist_id"], r["rel_norm"], r["rank"]) for r in fetchall(sql, ("ai:%",))]
    with _LOCK:
        s = fetchone("SELECT COUNT(*) AS n, SUM(rank) AS s FROM artist_related") or {}
        sig = (s.get("n"), s.get("s"))
        if _REL["rows"] is None or sig != _REL["sig"]:
            _REL["rows"] = [(r["artist_id"], r["rel_norm"], r["rank"]) for r in fetchall(sql, ("ai:%",))]
            _REL["sig"] = sig
        return _REL["rows"]


def clear():
    with _LOCK:
        _AUDIO.update(rows={}, stamp=None, n=None)
        _REL.update(sig=None, rows=None)
