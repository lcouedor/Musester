"""Playlists permanentes : une demande libre (« métal symphonique épique pour
courir », « mes chansons françaises douces ») → une playlist Spotify qui
reste, et se met à jour quand tu likes de nouveaux titres qui y ont leur place.

Différence avec l'ancienne version (une IA jugeait chaque morceau de la
source, très cher et lent) :
1. l'IA traduit UNE fois la demande en critères du vocabulaire du moteur ;
2. le moteur présélectionne sur la bibliothèque déjà analysée (gratuit) ;
3. l'IA ne relit que la présélection, et chaque verdict est mémorisé :
   une mise à jour ne paie que les nouveaux titres.
"""
import logging
import random
import uuid

import config
from db import fetchall, fetchone, execute
from engine.compose import resolve_priority, _order
from engine.data import load_catalog
from engine.fit import context_fit, theme_coherence
from engine.params import merged
from engine.vocab import FAMILY_LIST, MOODS, VOCALS, TEMPOS, CONTEXTS, BASE_CONTEXTS, FAMILY_FR
from services import llm
from services.auth import get_valid_token
from services.spotify import Spotify, SpotifyError
from util import jloads, jdumps, now_iso, norm, settings_get

logger = logging.getLogger(__name__)
MAX_SIZE = 200

_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "families": {"type": "array", "items": {"type": "string", "enum": FAMILY_LIST}},
        "exclude_families": {"type": "array", "items": {"type": "string", "enum": FAMILY_LIST}},
        "moods": {"type": "array", "items": {"type": "string", "enum": MOODS}},
        "exclude_moods": {"type": "array", "items": {"type": "string", "enum": MOODS}},
        "energy_min": {"type": "integer", "enum": [0, 1, 2, 3, 4, 5]},
        "energy_max": {"type": "integer", "enum": [0, 1, 2, 3, 4, 5]},
        "valence_min": {"type": "integer", "enum": [0, 1, 2, 3, 4, 5]},
        "valence_max": {"type": "integer", "enum": [0, 1, 2, 3, 4, 5]},
        "vocals": {"type": "array", "items": {"type": "string", "enum": VOCALS}},
        "tempos": {"type": "array", "items": {"type": "string", "enum": TEMPOS}},
        "contexts": {"type": "array", "items": {"type": "string", "enum": list(BASE_CONTEXTS)}},
        "artists": {"type": "array", "items": {"type": "string"}},
        "exclude_artists": {"type": "array", "items": {"type": "string"}},
        "include_discoveries": {"type": "boolean"},
        "size": {"type": "integer"},
        "summary": {"type": "string"},
        "check": {"type": "string"},
    },
    "required": ["name", "families", "exclude_families", "moods", "exclude_moods", "energy_min", "energy_max",
                 "valence_min", "valence_max", "vocals", "tempos", "contexts", "artists", "exclude_artists",
                 "include_discoveries", "size", "summary", "check"],
    "additionalProperties": False,
}

_SYSTEM = ("Tu traduis la demande d'un utilisateur (français) pour une playlist PERMANENTE construite à partir de "
           "ses titres likés, en critères structurés. Ne mets un critère que si la demande l'implique ; liste vide "
           "ou 0 = pas de contrainte. families : les familles qui correspondent (plusieurs si la demande est large). "
           "energy/valence sur 1..5 (1 très calme / très sombre, 5 maximale / très joyeuse). contexts : situations "
           "d'écoute évoquées. artists : seulement les artistes cités. include_discoveries : true seulement si la "
           "demande veut des titres hors de ses likes. size : nombre de titres demandé, 0 si non précisé. name : "
           "titre court et sympa (3-5 mots, français), sans date. summary : comment tu as compris la demande, une "
           "phrase simple en français. check : la demande reformulée en anglais pour un relecteur qui jugera "
           "chaque titre.\nContextes : " + ", ".join(f"{k} = {v['desc']}" for k, v in BASE_CONTEXTS.items())
           + "\nFamilles : " + ", ".join(f"{k} ({v})" for k, v in FAMILY_FR.items()))


def interpret(prompt: str) -> dict:
    c = llm.structured(config.MODEL_CLASSIFY, _SYSTEM, prompt[:600], _SCHEMA, name="permanent")
    c["size"] = max(0, min(MAX_SIZE, int(c.get("size") or 0)))
    return c


# ------------------------------------------------------------- sélection
def _passes(t: dict, c: dict, tol: int = 0) -> bool:
    f = t["f"]
    names = {norm(a) for a in t["artist_names"]}
    if names & {norm(a) for a in c["exclude_artists"]}:
        return False
    if f.get("family") in c["exclude_families"]:
        return False
    if set(f.get("moods") or []) & set(c["exclude_moods"]):
        return False
    wanted_artist = bool(names & {norm(a) for a in c["artists"]})
    if c["artists"] and not c["families"] and not wanted_artist:
        return False
    if c["families"] and not wanted_artist:
        if max(theme_coherence(f, fam) for fam in c["families"]) < 0.5:
            return False
    e, v = f.get("energy") or 3, f.get("valence") or 3
    if c["energy_min"] and e < c["energy_min"] - tol:
        return False
    if c["energy_max"] and e > c["energy_max"] + tol:
        return False
    if c["valence_min"] and v < c["valence_min"] - tol:
        return False
    if c["valence_max"] and v > c["valence_max"] + tol:
        return False
    if c["vocals"] and f.get("vocals") not in c["vocals"] and not tol:
        return False
    if c["tempos"] and f.get("tempo") not in c["tempos"] and not tol:
        return False
    return True


def _score(t: dict, c: dict, catalog: dict) -> float:
    f = t["f"]
    s = 0.0
    if c["families"]:
        s += max(theme_coherence(f, fam) for fam in c["families"])
    if c["moods"]:
        s += 0.5 * min(2, len(set(f.get("moods") or []) & set(c["moods"])))
    if c["contexts"]:
        s += sum(context_fit(f, ctx)[0] for ctx in c["contexts"]) / len(c["contexts"])
    if {norm(a) for a in t["artist_names"]} & {norm(a) for a in c["artists"]}:
        s += 1.0
    status = t.get("_prio", ("normal",))[0]
    s += {"must": 0.4, "favorite": 0.3, "deepen": 0.15}.get(status, 0)
    s += 0.3 * min(1.0, t.get("plays_decay", 0) / 3) + 0.2 * t.get("top_track", 0)
    return s


_V_SCHEMA = {"type": "object", "properties": {"keep": {"type": "array", "items": {"type": "integer"}}},
             "required": ["keep"], "additionalProperties": False}
_V_SYSTEM = ("You curate a playlist. Given the request and a numbered list of songs (with their analysed style), "
             "return the numbers of the songs that genuinely belong in it. Use your knowledge of each song. Be "
             "reasonably strict: when a song clearly does not fit the request, leave it out.")


def _verify(c: dict, prompt: str, cands: list, verdicts: dict) -> None:
    todo = [t for t in cands if t["id"] not in verdicts]
    for i in range(0, len(todo), 60):
        batch = todo[i:i + 60]
        lines = []
        for j, t in enumerate(batch):
            f = t["f"]
            lines.append(f"{j}. {t['name']} — {', '.join(t['artist_names'][:2])} | {f.get('subgenre') or f.get('family')}"
                         f" | energy {f.get('energy')}/5 | mood {', '.join(f.get('moods') or [])}")
        user = f"Request (French): {prompt}\nMeaning: {c['check']}\nSongs:\n" + "\n".join(lines)
        try:
            out = llm.structured(config.MODEL_CLASSIFY, _V_SYSTEM, user, _V_SCHEMA, name="keep")
        except Exception as e:
            logger.warning("permanent verify failed: %s", e)
            continue  # sans verdict : retentés à la prochaine mise à jour
        keep = {k for k in out.get("keep", []) if isinstance(k, int)}
        for j, t in enumerate(batch):
            verdicts[t["id"]] = j in keep


def select(catalog: dict, c: dict, prompt: str, verdicts: dict, excluded: set, current: list = None) -> list:
    pool = []
    for t in catalog["tracks"].values():
        if not t.get("f") or t["id"] in excluded:
            continue
        if not t["liked"] and not (c["include_discoveries"] and t.get("disc")):
            continue
        t["_prio"] = resolve_priority(t, catalog["priorities"])
        if t["_prio"][0] == "avoid":
            continue
        pool.append(t)
    want = c["size"] or MAX_SIZE
    strict = [t for t in pool if _passes(t, c)]
    if len(strict) < min(want, 25):
        strict = [t for t in pool if _passes(t, c, tol=1)]
    ranked = sorted(strict, key=lambda t: -_score(t, c, catalog))
    shortlist = ranked[: int(want * 1.6) + 20]
    # Les titres déjà dans la playlist restent candidats (pas de va-et-vient)
    have = {t["id"] for t in shortlist}
    ok_ids = {t["id"] for t in strict}
    shortlist += [catalog["tracks"][i] for i in (current or []) if i in ok_ids and i not in have]
    _verify(c, prompt, shortlist, verdicts)
    kept = [t for t in shortlist if verdicts.get(t["id"])]
    kept = kept[:want]
    tracks = {t["id"]: t for t in kept}
    return _order("drive", [t["id"] for t in kept], tracks, random.Random(len(kept)))


# --------------------------------------------------------------- actions
def _sync(sp: Spotify, user_id: str, row: dict, name: str, desc: str, ids: list) -> str:
    sid = row.get("spotify_id") if row else None
    if sid:
        try:
            sp.update_details(sid, name=name, description=desc)
            sp.replace_items(sid, ids)
            return sid
        except SpotifyError as e:
            if e.status != 404:
                raise
    pl = sp.create_playlist(user_id, name, desc)
    sp.replace_items(pl["id"], ids)
    return pl["id"]


def _desc(prompt: str) -> str:
    return f"Musester · playlist permanente · « {prompt[:200]} »"


def create(job, user_id: str, prompt: str) -> dict:
    job.update("Je comprends ta demande…", force=True)
    c = interpret(prompt)
    pid = uuid.uuid4().hex[:12]
    now = now_iso()
    execute("""INSERT INTO permanent_playlists (id, user_id, name, prompt, criteria, track_ids, excluded, status,
               created_at, updated_at) VALUES (?, ?, ?, ?, ?, '[]', '[]', 'building', ?, ?)""",
            (pid, user_id, c["name"][:60], prompt, jdumps({**c, "verdicts": {}}), now, now))
    return _build(job, user_id, pid)


def refresh(job, user_id: str, pid: str, reinterpret: bool = False) -> dict:
    row = fetchone("SELECT * FROM permanent_playlists WHERE id = ? AND user_id = ?", (pid, user_id))
    if not row:
        raise ValueError("Playlist introuvable")
    if reinterpret:
        job.update("Je comprends ta demande…", force=True)
        c = interpret(row["prompt"])
        execute("UPDATE permanent_playlists SET criteria = ?, name = ? WHERE id = ?",
                (jdumps({**c, "verdicts": {}}), c["name"][:60], pid))
    return _build(job, user_id, pid)


def _build(job, user_id: str, pid: str) -> dict:
    row = fetchone("SELECT * FROM permanent_playlists WHERE id = ?", (pid,))
    c = jloads(row["criteria"], {})
    verdicts = c.pop("verdicts", {}) or {}
    excluded = set(jloads(row["excluded"], []))
    params = merged(settings_get(user_id).get("engine"))
    job.update("Je parcours ta bibliothèque…", force=True)
    catalog = load_catalog(user_id, params)
    before = jloads(row["track_ids"], [])
    job.update("Je vérifie chaque titre…", force=True)
    ids = select(catalog, c, row["prompt"], verdicts, excluded, before)
    if not ids:
        execute("UPDATE permanent_playlists SET status = 'empty', criteria = ?, updated_at = ? WHERE id = ?",
                (jdumps({**c, "verdicts": verdicts}), now_iso(), pid))
        raise ValueError("Aucun titre de ta bibliothèque ne correspond à cette demande")
    job.update("Synchronisation Spotify…", force=True)
    sp = Spotify(get_valid_token(user_id))
    sid = _sync(sp, user_id, row, row["name"], _desc(row["prompt"]), ids)
    added = len(set(ids) - set(before))
    execute("""UPDATE permanent_playlists SET spotify_id = ?, track_ids = ?, criteria = ?, status = 'active',
               summary = ?, updated_at = ? WHERE id = ?""",
            (sid, jdumps(ids), jdumps({**c, "verdicts": verdicts}),
             jdumps({"added": added, "removed": len(set(before) - set(ids)), "at": now_iso()}), now_iso(), pid))
    return {"id": pid, "spotify_id": sid, "count": len(ids), "added": added}


def remove_track(user_id: str, pid: str, tid: str):
    row = fetchone("SELECT * FROM permanent_playlists WHERE id = ? AND user_id = ?", (pid, user_id))
    if not row:
        raise ValueError("Playlist introuvable")
    ids = [i for i in jloads(row["track_ids"], []) if i != tid]
    excluded = list(set(jloads(row["excluded"], [])) | {tid})
    if row["spotify_id"]:
        Spotify(get_valid_token(user_id)).replace_items(row["spotify_id"], ids)
    execute("UPDATE permanent_playlists SET track_ids = ?, excluded = ?, updated_at = ? WHERE id = ?",
            (jdumps(ids), jdumps(excluded), now_iso(), pid))


def delete(user_id: str, pid: str):
    row = fetchone("SELECT * FROM permanent_playlists WHERE id = ? AND user_id = ?", (pid, user_id))
    if not row:
        return
    if row["spotify_id"]:
        try:
            Spotify(get_valid_token(user_id)).delete_playlist(row["spotify_id"])
        except SpotifyError as e:
            if e.status not in (404, 400):
                raise
    execute("UPDATE permanent_playlists SET status = 'deleted', updated_at = ? WHERE id = ?", (now_iso(), pid))


def auto_update(user_id: str, job=None) -> int:
    """Appelé par la préparation : ajoute les nouveaux likes qui y ont leur place."""
    n = 0
    for row in fetchall("""SELECT id, updated_at FROM permanent_playlists WHERE user_id = ? AND status = 'active'
                           AND auto_update = 1""", (user_id,)):
        newer = fetchone("SELECT COUNT(*) AS n FROM library WHERE user_id = ? AND added_at > ? AND removed_at IS NULL",
                         (user_id, row["updated_at"]))
        if newer and newer["n"]:
            try:
                n += _build(job or _NoJob(), user_id, row["id"])["added"]
            except Exception as e:
                logger.warning("permanent auto-update %s failed: %s", row["id"], e)
    return n


class _NoJob:
    def update(self, *a, **k):
        pass

    def check_cancel(self):
        pass
