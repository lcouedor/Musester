"""Demandes à thème (5.36) : « Noël », « faire le sapin », « road trip ».

Un thème ne se mesure pas sur la fiche d'un titre (énergie, voix, humeurs…).
Deux outils, seulement quand la demande en a un :
- **Titres pour le thème** : l'IA qui lit la demande nomme une vingtaine de
  vrais titres qui y collent ; on les cherche sur Spotify et ils entrent dans
  les découvertes (les chants de Noël sont rarement dans une bibliothèque).
  Retenus par thème dans `theme_tracks`, pour la recomposition (« Refaire »).
- **Note par l'IA** : une fois les candidats réunis (sélection + les mieux
  placés derrière), l'IA note chacun de 0 (hors sujet) à 3 (en plein dedans).
  La composition recommence avec ces notes : un titre n'est remplacé que par
  un candidat qui fait mieux en tout (son, thème, le reste), jamais pour
  remplacer.
"""
import logging
from concurrent.futures import ThreadPoolExecutor

import config
from db import fetchone, fetchall, execute
from services import llm
from util import jdumps, jloads, norm, norm_title, now_iso

logger = logging.getLogger(__name__)


def _key(theme: str) -> str:
    return norm(theme or "")[:80]


def known_ids(user_id: str, theme: str) -> list:
    if not theme:
        return []
    r = fetchone("SELECT ids FROM theme_tracks WHERE user_id = ? AND theme = ?", (user_id, _key(theme)))
    return jloads(r["ids"], []) if r else []


def find_tracks(sp, user_id: str, note: dict, job=None) -> list:
    """Titres nommés par l'IA pour le thème → ids (déjà connus ou ajoutés aux
    découvertes et classés tout de suite)."""
    theme, wanted = (note or {}).get("theme"), (note or {}).get("theme_tracks") or []
    if not theme or not wanted:
        return known_ids(user_id, theme)
    from ingest.discovery import _Pool, verify_on_spotify
    from ingest.scene_fill import analyse
    if job:
        job.update(f"Je cherche des titres pour « {theme} »…", force=True)

    # Déjà dans la base commune (un autre compte l'a trouvé, classé, analysé) :
    # pas de recherche Spotify ni de nouvelle analyse (5.37)
    def known(x):
        for r in fetchall("SELECT id, name, artist_names FROM tracks WHERE LOWER(name) LIKE ? LIMIT 30",
                          (f"%{x['title'].split(' (')[0].split(' - ')[0][:40].lower().replace('%', '').replace('_', '')}%",)):
            if norm_title(r["name"]) == norm_title(x["title"]) \
                    and any(norm(a) == norm(x["artist"]) for a in jloads(r["artist_names"], [])):
                return {"id": r["id"], "name": r["name"], "artists": [{"name": x["artist"]}], "_known": True}
        return None

    def look(x):
        try:
            return known(x) or verify_on_spotify(sp, x["artist"], x["title"])
        except Exception:
            return None
    with ThreadPoolExecutor(6) as ex:
        found = [t for t in ex.map(look, wanted[:24]) if t]
    pool = _Pool(user_id)
    ids, added = [], []
    for t in found:
        if pool.add(t, "theme", f"Pour « {theme} »"[:80], theme[:80], 0.7):
            added.append(t["id"])
        ids.append(t["id"])
    pool.flush()
    if added:
        try:
            analyse(added)
        except Exception as e:
            logger.warning("theme analyse failed: %s", e)
    ids = list(dict.fromkeys(known_ids(user_id, theme) + ids))[:60]
    execute("""INSERT INTO theme_tracks (user_id, theme, ids, updated_at) VALUES (?, ?, ?, ?)
               ON CONFLICT (user_id, theme) DO UPDATE SET ids = excluded.ids, updated_at = excluded.updated_at""",
            (user_id, _key(theme), jdumps(ids), now_iso()))
    if added:
        from engine.data import invalidate
        invalidate(user_id)
    return ids


_SYSTEM = """On te donne une demande de playlist avec un thème (« Noël », « faire le sapin », « musique bretonne de festival »…) et une liste de titres candidats. Note chaque titre selon qu'il colle au THÈME et à la demande complète : 3 = en plein dedans (chanson de Noël pour Noël, groupe breton pour de la musique bretonne), 2 = va très bien avec, 1 = neutre, ne dépare pas, 0 = hors sujet ou à contre-emploi. Quand la demande vise un type de musique (une région, une tradition, une fête), un titre qui n'en fait pas partie vaut 0 même si son ambiance va (un tube festif d'ailleurs, de la chanson parodique, du rap d'un autre pays pour « musique bretonne de festival » ; une chanson triste de rupture pour une fête). Juge le titre, l'artiste, la langue et ce que tu sais de la chanson ; si tu ne connais pas le titre, juge sur l'artiste, et mets 1 seulement si tu ne peux vraiment pas trancher."""

_SCHEMA = {
    "type": "object",
    "properties": {"scores": {"type": "array", "items": {
        "type": "object", "properties": {"i": {"type": "integer"}, "s": {"type": "integer", "enum": [0, 1, 2, 3]}},
        "required": ["i", "s"], "additionalProperties": False}}},
    "required": ["scores"], "additionalProperties": False,
}

_CACHE = {}


def score(tracks: dict, ids: list, theme: str, request: str = "") -> dict:
    """→ {id: 0..3}. Un seul appel léger (≈150 titres) ; mémorisé par thème."""
    ids = [i for i in dict.fromkeys(ids) if i in tracks]
    key = _key(theme) + "|" + norm(request or "")[:120]
    memo = _CACHE.setdefault(key, {})
    todo = [i for i in ids if i not in memo]
    if todo:
        lines = "\n".join(f"{n}. {tracks[i]['name']} — {', '.join(tracks[i].get('artist_names') or [])}"
                          for n, i in enumerate(todo))
        user = f"Thème : {theme}\nDemande complète : {request or theme}\n\nTitres :\n{lines}"
        try:
            out = llm.structured(config.MODEL_LIGHT, _SYSTEM, user, _SCHEMA, name="theme_scores", effort="none")
            for x in out.get("scores") or []:
                if 0 <= x.get("i", -1) < len(todo):
                    memo[todo[x["i"]]] = int(x["s"])
        except Exception as e:
            logger.warning("theme scoring failed: %s", e)
            return {}
        if len(_CACHE) > 50:
            _CACHE.clear()
    return {i: memo[i] for i in ids if i in memo}
