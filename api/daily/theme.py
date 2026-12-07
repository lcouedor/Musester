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


_MORE_SYSTEM = """On te donne une demande de playlist avec un thème (une tradition, une région, une fête, une occasion). Nomme de vrais titres disponibles sur Spotify (artiste principal, titre officiel exact) qui sont EN PLEIN dans ce thème et gardent l'esprit de la demande complète (énergie, ambiance, époque). Variés : au moins 15 artistes différents, des classiques et des titres moins connus, pas plus de 3 titres par artiste. Pas de parodie ni de chanson humoristique sur le thème quand la demande vise une musique (« musique bretonne de festival » : des groupes et musiciens bretons, pas des chansons qui parlent de la Bretagne). Ne reprends pas les titres déjà listés."""

_MORE_SCHEMA = {
    "type": "object",
    "properties": {"tracks": {"type": "array", "items": {
        "type": "object", "properties": {"artist": {"type": "string"}, "title": {"type": "string"}},
        "required": ["artist", "title"], "additionalProperties": False}}},
    "required": ["tracks"], "additionalProperties": False,
}


def more_titles(theme: str, request: str, have: list, n: int = 40) -> list:
    """Une vingtaine de titres nommés à la lecture de la demande ne font pas
    90 minutes : l'IA en nomme d'autres, dédiés au thème (5.39)."""
    known = "\n".join(f"- {x.get('artist')} — {x.get('title')}" for x in have[:40])
    user = f"Thème : {theme}\nDemande complète : {request or theme}\nNombre de titres : {n}\n\nDéjà listés :\n{known or '(aucun)'}"
    try:
        out = llm.structured(config.MODEL_DISCOVERY, _MORE_SYSTEM, user, _MORE_SCHEMA, name="theme_more", effort="none")
    except Exception as e:
        logger.warning("theme more titles failed: %s", e)
        return []
    return [x for x in out.get("tracks") or [] if x.get("artist") and x.get("title")][:n]


_SCENE_SYSTEM = """On te donne une demande de playlist avec un thème et des artistes proches (d'après Deezer) des artistes du thème. Les proches débordent souvent (variété d'un chanteur qui a fait un disque dans le thème, chansons humoristiques). Garde seulement les artistes dont la musique est EN PLEIN dans le thème (pour « musique bretonne de festival » : groupes, bagadoù, chanteurs et musiciens bretons ou celtiques ; pas la variété française ni l'humour). En cas de doute, écarte. Renvoie les numéros gardés."""

_SCENE_SCHEMA = {
    "type": "object",
    "properties": {"keep": {"type": "array", "items": {"type": "integer"}}},
    "required": ["keep"], "additionalProperties": False,
}


def scene_artists(theme: str, request: str, artists: list, k: int = 20) -> list:
    """Les proches (Deezer) des artistes du thème, triés par l'IA (5.40) :
    la scène bretonne de Tri Yann et Stivell, pas la variété voisine de
    Nolwenn Leroy."""
    names = list(dict.fromkeys(norm(a) for a in artists if a))[:40]
    if not names:
        return []
    rows = fetchall(f"SELECT id, name FROM artists WHERE LOWER(name) IN ({','.join('?' * len(names))})",
                    [a.lower() for a in dict.fromkeys(artists)][:40])
    ids = [r["id"] for r in rows if norm(r["name"]) in names]
    if not ids:
        return []
    rel = fetchall(f"SELECT rel_name, rank FROM artist_related WHERE artist_id IN ({','.join('?' * len(ids))}) "
                   "AND rel_dz NOT LIKE ?", ids + ["ai:%"])
    count = {}
    for r in rel:
        if norm(r["rel_name"]) in names:
            continue
        c = count.setdefault(r["rel_name"], [0, 99])
        c[0] += 1
        c[1] = min(c[1], r["rank"] or 25)
    cands = [n for n, _ in sorted(count.items(), key=lambda x: (-x[1][0], x[1][1]))][:60]
    if not cands:
        return []
    lines = "\n".join(f"{i}. {n}" for i, n in enumerate(cands))
    try:
        out = llm.structured(config.MODEL_LIGHT, _SCENE_SYSTEM,
                             f"Thème : {theme}\nDemande complète : {request or theme}\n\nArtistes :\n{lines}",
                             _SCENE_SCHEMA, name="theme_scene", effort="none")
    except Exception as e:
        logger.warning("theme scene failed: %s", e)
        return []
    return [cands[i] for i in out.get("keep") or [] if 0 <= i < len(cands)][:k]


def find_tracks(sp, user_id: str, note: dict, job=None, request: str = "") -> list:
    """Titres nommés par l'IA pour le thème → ids (déjà connus ou ajoutés aux
    découvertes et classés tout de suite)."""
    theme, wanted = (note or {}).get("theme"), list((note or {}).get("theme_tracks") or [])
    if not theme:
        return known_ids(user_id, theme)
    from ingest.discovery import _Pool, _bad_version, verify_on_spotify
    from ingest.scene_fill import analyse, _artist_tracks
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
    wanted = wanted[:24] + more_titles(theme, request or note.get("summary") or theme, wanted)
    with ThreadPoolExecutor(8) as ex:
        found = [t for t in ex.map(look, wanted) if t]

    # Une vingtaine de titres nommés ne font pas 90 minutes (5.38) : d'autres
    # titres des artistes du thème, pris d'abord dans la base commune, sinon
    # cherchés sur Spotify. L'IA les note ensuite comme les autres
    def more(artist):
        got = []
        try:
            for r in fetchall("SELECT t.id, t.name, t.artist_names FROM tracks t JOIN track_ai a ON a.track_id = t.id "
                              "WHERE LOWER(t.artist_names) LIKE ? LIMIT 20",
                              (f"%{artist[:40].lower().replace('%', '').replace('_', '')}%",)):
                names = jloads(r["artist_names"], [])
                if names and norm(names[0]) == norm(artist) and not _bad_version(r["name"], ""):
                    got.append({"id": r["id"], "name": r["name"], "artists": [{"name": artist}], "_known": True})
            if len(got) < 3 and sp:
                got += _artist_tracks(sp, artist, [], 4)
        except Exception as e:
            logger.warning("theme artist %s: %s", artist, e)
        return got[:4]
    artists = list(dict.fromkeys(x["artist"] for x in wanted if x.get("artist")))[:24]
    # La scène des artistes du thème, triée par l'IA (5.40)
    artists += scene_artists(theme, request or note.get("summary") or theme, artists)
    with ThreadPoolExecutor(8) as ex:
        found += [t for ts in ex.map(more, artists) for t in ts]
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
    ids = list(dict.fromkeys(ids + known_ids(user_id, theme)))[:150]
    execute("""INSERT INTO theme_tracks (user_id, theme, ids, updated_at) VALUES (?, ?, ?, ?)
               ON CONFLICT (user_id, theme) DO UPDATE SET ids = excluded.ids, updated_at = excluded.updated_at""",
            (user_id, _key(theme), jdumps(ids), now_iso()))
    if added:
        from engine.data import invalidate
        invalidate(user_id)
    return ids


_SYSTEM = """On te donne une demande de playlist avec un thème (« Noël », « faire le sapin », « musique bretonne de festival »…) et une liste de titres candidats. Note chaque titre selon qu'il colle au THÈME et à la demande complète : 3 = en plein dedans (chanson de Noël pour Noël, groupe breton pour de la musique bretonne), 2 = va très bien avec, 1 = neutre, ne dépare pas, 0 = hors sujet ou à contre-emploi. Quand la demande vise un type de musique (une région, une tradition, une fête), un titre qui n'en fait pas partie vaut 0 même si son ambiance va (un tube festif d'ailleurs, de la chanson parodique, du rap d'un autre pays pour « musique bretonne de festival » ; une chanson triste de rupture pour une fête). Une chanson humoristique ou parodique qui parle du thème sans en être (pour « musique bretonne » : une parodie sur les Bretons, du rap comique régional) vaut 1 au plus. Juge le titre, l'artiste, la langue et ce que tu sais de la chanson ; si tu ne connais pas le titre, juge sur l'artiste, et mets 1 seulement si tu ne peux vraiment pas trancher."""

_SCHEMA = {
    "type": "object",
    "properties": {"scores": {"type": "array", "items": {
        "type": "object", "properties": {"i": {"type": "integer"}, "s": {"type": "integer", "enum": [0, 1, 2, 3]}},
        "required": ["i", "s"], "additionalProperties": False}}},
    "required": ["scores"], "additionalProperties": False,
}

_CACHE = {}


def _score_batch(tracks: dict, todo: list, theme: str, request: str) -> dict:
    lines = "\n".join(f"{n}. {tracks[i]['name']} — {', '.join(tracks[i].get('artist_names') or [])}"
                      for n, i in enumerate(todo))
    user = f"Thème : {theme}\nDemande complète : {request or theme}\n\nTitres ({len(todo)}, note-les tous) :\n{lines}"
    try:
        out = llm.structured(config.MODEL_LIGHT, _SYSTEM, user, _SCHEMA, name="theme_scores", effort="none")
    except Exception as e:
        logger.warning("theme scoring failed: %s", e)
        return {}
    return {todo[x["i"]]: int(x["s"]) for x in out.get("scores") or [] if 0 <= x.get("i", -1) < len(todo)}


def score(tracks: dict, ids: list, theme: str, request: str = "") -> dict:
    """→ {id: 0..3}. Par paquets de 30 en parallèle : sur une longue liste,
    l'IA en oubliait près de la moitié (5.38) ; les oubliés sont renotés une
    fois. Mémorisé par thème."""
    ids = [i for i in dict.fromkeys(ids) if i in tracks]
    key = _key(theme) + "|" + norm(request or "")[:120]
    memo = _CACHE.setdefault(key, {})
    for _ in range(2):
        todo = [i for i in ids if i not in memo]
        if not todo:
            break
        with ThreadPoolExecutor(6) as ex:
            for got in ex.map(lambda b: _score_batch(tracks, b, theme, request),
                              [todo[k:k + 30] for k in range(0, len(todo), 30)]):
                memo.update(got)
    if len(_CACHE) > 50:
        _CACHE.clear()
        _CACHE[key] = memo
    return {i: memo[i] for i in ids if i in memo}
