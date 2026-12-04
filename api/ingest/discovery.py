"""Alimentation du pool de découverte (brief §9).

Niveau 1 — nouveaux titres d'artistes connus :
  · titres non likés des albums enregistrés
  · albums des artistes/albums « à approfondir » (catalogue Spotify)
  · titres phares (Deezer) des artistes les plus écoutés
  · nouvelles sorties (< 2 mois) des artistes les plus écoutés
Niveau 2 — nouveaux artistes proches : artistes similaires Deezer des artistes
  favoris, leurs titres phares.
Niveau 3 — élargissement progressif : l'IA propose des artistes « passerelles »
  dans des univers voisins (pas éloignés) de ceux que l'on écoute.

Toute suggestion externe (Deezer, IA) est vérifiée sur Spotify avant usage :
par ISRC quand on l'a (correspondance exacte), sinon par recherche avec
contrôle strict de l'artiste et du titre normalisés — on évite ainsi les
morceaux inexistants, les homonymes et les mauvaises versions (live, remix,
karaoké…).
"""
import logging
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor

import config
from db import fetchall, executemany, execute
from engine.vocab import FAMILIES, FAMILY_LIST, FAMILY_FR, CONTEXTS
from ingest.library import store_tracks
from services import deezer, llm
from services.spotify import Spotify, SpotifyError
from util import jloads, now_iso, norm, norm_title, state_get, state_set, days_since

logger = logging.getLogger(__name__)

_BAD_VERSION = re.compile(r"\b(live|karaoke|instrumental version|remix|acoustic|cover|8-bit|lullaby|piano version)\b", re.I)


def _bad_version(candidate: str, wanted: str) -> bool:
    m = _BAD_VERSION.search(candidate or "")
    return bool(m) and not _BAD_VERSION.search(wanted or "")


def verify_on_spotify(sp: Spotify, artist: str, title: str, isrc: str = None):
    """→ objet track Spotify ou None."""
    try:
        if isrc:
            for t in sp.search_tracks(f"isrc:{isrc}", limit=3):
                if any(norm(a["name"]) == norm(artist) for a in t.get("artists", [])):
                    return t
        for q in (f'track:"{title}" artist:"{artist}"', f"{artist} {title}"):
            for t in sp.search_tracks(q, limit=10):
                if not any(norm(a["name"]) == norm(artist) for a in t.get("artists", [])):
                    continue
                if norm_title(t["name"]) != norm_title(title):
                    continue
                if _bad_version(t["name"], title) or _bad_version((t.get("album") or {}).get("name"), title):
                    continue
                return t
    except SpotifyError as e:
        logger.debug("verify failed for %s - %s: %s", artist, title, e)
    return None


class _Pool:
    def __init__(self, user_id):
        self.user_id = user_id
        self.liked = {r["track_id"] for r in fetchall(
            "SELECT track_id FROM library WHERE user_id = ? AND removed_at IS NULL", (user_id,))}
        self.existing = {r["track_id"] for r in fetchall(
            "SELECT track_id FROM discovery WHERE user_id = ?", (user_id,))} | self.liked
        # Clés artiste+titre pour repérer les autres éditions d'un morceau déjà liké
        self.keys = set()
        for r in fetchall("""SELECT t.name, t.artist_names FROM library l JOIN tracks t ON t.id = l.track_id
                             WHERE l.user_id = ?""", (user_id,)):
            names = jloads(r["artist_names"], [])
            if names:
                self.keys.add((norm(names[0]), norm_title(r["name"])))
        self.rows, self.tracks = [], []

    def has(self, artist: str, title: str) -> bool:
        return (norm(artist), norm_title(title)) in self.keys

    def add(self, t: dict, source: str, reason: str, seed: str, quality: float) -> bool:
        if not t or not t.get("id") or t["id"] in self.existing:
            return False
        a = (t.get("artists") or [{}])[0].get("name", "")
        key = (norm(a), norm_title(t.get("name")))
        if key in self.keys:
            return False
        self.existing.add(t["id"])
        self.keys.add(key)
        self.tracks.append(t)
        self.rows.append((self.user_id, t["id"], source, reason, seed, quality, now_iso()))
        return True

    def flush(self):
        store_tracks([t for t in self.tracks if t.get("album")])
        executemany("""INSERT INTO discovery (user_id, track_id, source, reason, seed, quality, status, added_at)
                       VALUES (?, ?, ?, ?, ?, ?, 'active', ?) ON CONFLICT DO NOTHING""", self.rows)
        n = len(self.rows)
        self.rows, self.tracks = [], []
        return n


def _seed_artists(user_id: str, catalog: dict, n: int = 25) -> list:
    aff = catalog["artist_aff"]
    names = {}
    for t in catalog["tracks"].values():
        for aid, name in zip(t["artist_ids"], t["artist_names"]):
            names[aid] = name
    ranked = sorted(((a, v) for a, v in aff.items() if a in names), key=lambda x: -x[1])
    return [(a, names[a], v) for a, v in ranked[:n]]


def _deezer_artist_id(spotify_artist_id: str, name: str):
    row = fetchall("SELECT deezer_id FROM artists WHERE id = ?", (spotify_artist_id,))
    if row and row[0]["deezer_id"]:
        return row[0]["deezer_id"]
    for a in deezer.search_artist(name):
        if norm(a.get("name")) == norm(name):
            execute("UPDATE artists SET deezer_id = ? WHERE id = ?", (str(a["id"]), spotify_artist_id))
            return str(a["id"])
    return None


NEW_RELEASE_DAYS = 60


def _explore_items(sp, pool, items, rng) -> int:
    """Quelques titres pris dans les albums d'artistes / albums « à explorer »."""
    n = 0
    for d in items:
        try:
            if d["scope"] == "artist":
                albums = sp.artist_albums(d["item_id"], limit=20)
                rng.shuffle(albums)
                albums = albums[:2]
            else:
                albums = [{"id": d["item_id"]}]
            for al in albums:
                full = sp.album(al["id"])
                items_ = full.get("tracks", {}).get("items", [])
                for t in rng.sample(items_, k=min(6, len(items_))):
                    t["album"] = {k: full.get(k) for k in ("id", "name", "album_type", "release_date", "images")}
                    if pool.add(t, "deepen", f"Exploration de « {full.get('name')} »", d["item_id"], 0.75):
                        n += 1
        except SpotifyError as e:
            logger.info("deepen %s failed: %s", d["item_id"], e)
    return n


def _new_releases(sp, pool, seeds, rng, cap) -> int:
    """Sorties de moins de 2 mois (album ou single) des artistes que tu
    écoutes le plus : 1 à 2 titres par sortie."""
    from datetime import date, timedelta
    since = (date.today() - timedelta(days=NEW_RELEASE_DAYS)).isoformat()
    n = 0
    for aid, name, _aff in seeds:
        if n >= cap:
            break
        recent = [a for a in sp.artist_albums(aid, limit=10)
                  if (a.get("release_date") or "") >= since and a.get("album_group") != "appears_on"]
        for al in recent[:2]:
            full = sp.album(al["id"])
            items = [t for t in full.get("tracks", {}).get("items", [])
                     if any(x.get("id") == aid for x in t.get("artists") or [])]
            got = 0
            for t in rng.sample(items, k=len(items)):
                if got >= (2 if full.get("album_type") == "album" else 1) or n >= cap:
                    break
                if pool.has(name, t.get("name", "")) or _bad_version(t.get("name"), ""):
                    continue
                t["album"] = {k: full.get(k) for k in ("id", "name", "album_type", "release_date", "images")}
                if pool.add(t, "new_release", f"Nouvelle sortie de {name}", aid, 0.72):
                    got += 1
                    n += 1
    return n


def explore_now(job, user_id: str, scope: str, item_id: str) -> dict:
    """Juste après un passage en « À explorer » : quelques titres tout de
    suite dans le pool (sans attendre la découverte du lendemain), analysés."""
    from ingest.prep import enrich_and_classify
    from engine.data import invalidate
    from services.auth import get_valid_token
    sp = Spotify(get_valid_token(user_id))
    pool = _Pool(user_id)
    job.update("Je cherche des titres à explorer…", force=True)
    n = _explore_items(sp, pool, [{"scope": scope, "item_id": item_id}], random.Random())
    pool.flush()
    if n:
        job.update("Analyse des nouveaux titres…", force=True)
        enrich_and_classify(user_id, job)
    invalidate(user_id)
    return {"added": n}


def refresh(sp: Spotify, user_id: str, catalog: dict, job=None, budget: int = 70) -> dict:
    rng = random.Random()
    pool = _Pool(user_id)
    stats = {}

    def step(msg):
        if job:
            job.check_cancel()
            job.update(f"Découverte : {msg}", {"step": "discovery"}, force=True)

    _hygiene(user_id, catalog)

    # --- 1a. albums enregistrés : titres non likés
    step("albums enregistrés")
    rows = fetchall("""SELECT t.id, t.name, t.artist_names, t.album_name, t.album_id FROM saved_albums s
                       JOIN tracks t ON t.album_id = s.album_id
                       WHERE s.user_id = ?""", (user_id,))
    rng.shuffle(rows)
    n = 0
    for r in rows:
        if n >= budget * 0.15:
            break
        names = jloads(r["artist_names"], [])
        if r["id"] in pool.existing or (names and pool.has(names[0], r["name"])):
            continue
        # Ligne déjà en base (tracks) : on ajoute directement au pool
        pool.existing.add(r["id"])
        pool.rows.append((user_id, r["id"], "saved_album", f"Album enregistré « {r['album_name']} »",
                          r["album_id"], 0.7, now_iso()))
        n += 1
    stats["saved_album"] = n

    # --- 1b. à approfondir : explorer les albums
    step("artistes à approfondir")
    deepen = fetchall("""SELECT scope, item_id, label FROM priorities WHERE user_id = ? AND status = 'deepen'
                         AND scope IN ('artist', 'album')""", (user_id,))
    rng.shuffle(deepen)
    stats["deepen"] = _explore_items(sp, pool, deepen[:4], rng)

    seeds = _seed_artists(user_id, catalog)
    known_names = {norm(name) for t in catalog["tracks"].values() if t["liked"] for name in t["artist_names"]}

    # --- 1c. titres phares d'artistes connus (hors likes)
    step("titres phares de tes artistes")
    n = 0
    for aid, name, _aff in rng.sample(seeds, k=min(10, len(seeds))):
        if n >= budget * 0.25:
            break
        got = 0
        sp_top = sp.artist_top_tracks(aid)
        if sp_top is not None:
            for st in sp_top:
                if got >= 2:
                    break
                if pool.has(name, st.get("name", "")) or _bad_version(st.get("name"), ""):
                    continue
                if pool.add(st, "artist_top", f"Titre phare de {name}", aid, 0.65):
                    got += 1
                    n += 1
            continue
        dz = _deezer_artist_id(aid, name)
        if not dz:
            continue
        for t in deezer.artist_top(dz, limit=10):
            if got >= 2:
                break
            if pool.has(name, t.get("title", "")):
                continue
            full = deezer.track(t["id"]) or t
            st = verify_on_spotify(sp, name, t.get("title", ""), full.get("isrc"))
            if st and pool.add(st, "artist_top", f"Titre phare de {name}", aid, 0.65):
                got += 1
                n += 1
    stats["artist_top"] = n

    # --- 1d. nouvelles sorties des artistes que tu écoutes (les niveaux
    # précédents ne les couvrent pas : albums au hasard, titres phares)
    step("nouvelles sorties")
    try:
        stats["new_release"] = _new_releases(sp, pool, seeds[:12], rng, int(budget * 0.15))
    except SpotifyError as e:
        logger.info("new releases failed: %s", e)

    # --- 2. artistes similaires (Deezer ; sinon l'IA, Deezer étant souvent
    # bloqué depuis les IP de datacenter)
    step("artistes proches")
    n = 0
    sample = rng.sample(seeds[:15], k=min(6, len(seeds[:15])))
    via_deezer = deezer.available() and bool(sample) and bool(_deezer_artist_id(sample[0][0], sample[0][1]))
    if via_deezer:
        for aid, name, _aff in sample:
            if n >= budget * 0.3:
                break
            dz = _deezer_artist_id(aid, name)
            if not dz:
                continue
            rel = [a for a in deezer.related_artists(dz, limit=15) if norm(a.get("name")) not in known_names]
            for pos, a in enumerate(rel[:8]):
                if pos >= 3 or n >= budget * 0.3:
                    break
                tops = deezer.artist_top(a["id"], limit=3)
                for t in tops[:2]:
                    full = deezer.track(t["id"]) or t
                    st = verify_on_spotify(sp, a["name"], t.get("title", ""), full.get("isrc"))
                    q = 0.75 - 0.06 * pos
                    if st and pool.add(st, "similar_artist", f"Dans la lignée de {name}", aid, q):
                        n += 1
                        break
    if n == 0 and sample:
        try:
            n = _ai_similar(sp, sample, pool, known_names, int(budget * 0.3))
        except Exception as e:
            logger.warning("AI similar failed: %s", e)
    stats["similar_artist"] = n

    # --- 3. élargissement par l'IA (hebdomadaire)
    last_ai = state_get(user_id, "last_ai_discovery")
    if not last_ai or days_since(last_ai) >= 6:
        step("élargissement des goûts (IA)")
        try:
            stats["ai_bridge"] = _ai_bridges(sp, user_id, catalog, seeds, pool, known_names)
            state_set(user_id, "last_ai_discovery", now_iso())
        except Exception as e:
            logger.warning("AI discovery failed: %s", e)

    stats["added"] = pool.flush()
    state_set(user_id, "last_discovery", now_iso())
    return stats


_AI_SCHEMA = {
    "type": "object",
    "properties": {"suggestions": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "artist": {"type": "string"},
            "tracks": {"type": "array", "items": {"type": "string"}},
            "bridge_from": {"type": "string"},
            "why": {"type": "string"},
        },
        "required": ["artist", "tracks", "bridge_from", "why"], "additionalProperties": False}}},
    "required": ["suggestions"], "additionalProperties": False,
}

_AI_SYSTEM = """You are a music discovery guide. Given a listener's taste profile, suggest artists they very likely do NOT know yet, that widen their taste PROGRESSIVELY: each suggestion must be a clear bridge from one artist they love (similar energy or mood or instrumentation) while leaning into a neighbouring style. Never jump to unrelated styles. Avoid the most famous mainstream artists and avoid every artist listed as known. For each artist give its 2 most representative studio tracks (exact official titles), the known artist it bridges from, and a 6-10 word French reason."""


def _ai_bridges(sp, user_id, catalog, seeds, pool, known_names) -> int:
    fams = {}
    for t in catalog["tracks"].values():
        if t["liked"] and t.get("f"):
            fams[t["f"].get("subgenre") or t["f"].get("family")] = fams.get(t["f"].get("subgenre") or t["f"].get("family"), 0) + 1
    top_styles = sorted(fams, key=lambda k: -fams[k])[:15]
    loved = [name for _a, name, _v in seeds[:25]]
    known_sample = sorted(known_names)[:200]
    user = (f"Loved artists (most listened first): {', '.join(loved)}\n"
            f"Main styles: {', '.join(top_styles)}\n"
            f"Already known artists (do not suggest): {', '.join(known_sample)}\n"
            "Suggest 8 artists.")
    out = llm.structured(config.MODEL_DISCOVERY, _AI_SYSTEM, user, _AI_SCHEMA, name="discovery")
    n = 0
    for s in out.get("suggestions", [])[:10]:
        if norm(s["artist"]) in known_names:
            continue
        for title in s.get("tracks", [])[:2]:
            st = verify_on_spotify(sp, s["artist"], title)
            if st and pool.add(st, "ai_bridge", f"Passerelle depuis {s['bridge_from']} — {s['why']}",
                               s["bridge_from"], 0.6):
                n += 1
                break
    return n


_SIM_SYSTEM = """You recommend music. For each seed artist, list 3 artists that sound genuinely close (same scene, era, energy, instrumentation) but are less famous than the seed. Never list an artist from the known list. For each, give its 2 most representative studio tracks with exact official titles."""

_SIM_SCHEMA = {
    "type": "object",
    "properties": {"seeds": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "seed": {"type": "string"},
            "similar": {"type": "array", "items": {
                "type": "object",
                "properties": {"artist": {"type": "string"}, "tracks": {"type": "array", "items": {"type": "string"}}},
                "required": ["artist", "tracks"], "additionalProperties": False}},
        },
        "required": ["seed", "similar"], "additionalProperties": False}}},
    "required": ["seeds"], "additionalProperties": False,
}


def _ai_similar(sp, sample, pool, known_names, cap) -> int:
    seed_ids = {name: aid for aid, name, _ in sample}
    user = ("Seed artists: " + ", ".join(seed_ids) + "\nKnown artists (exclude): "
            + ", ".join(sorted(known_names)[:250]))
    out = llm.structured(config.MODEL_DISCOVERY, _SIM_SYSTEM, user, _SIM_SCHEMA, name="similar")
    n = 0
    for block in out.get("seeds", []):
        seed = block.get("seed", "")
        for pos, a in enumerate(block.get("similar", [])[:3]):
            if n >= cap:
                return n
            if norm(a["artist"]) in known_names:
                continue
            for title in a.get("tracks", [])[:2]:
                st = verify_on_spotify(sp, a["artist"], title)
                if st and pool.add(st, "similar_artist", f"Dans la lignée de {seed}", seed_ids.get(seed, seed),
                                   0.72 - 0.06 * pos):
                    n += 1
                    break
    return n


def dedupe(user_id: str) -> int:
    """Retire du pool les découvertes qui sont une autre édition d'un titre
    déjà liké (même artiste principal + même titre sans suffixe de version)."""
    keys = {}
    for r in fetchall("""SELECT t.id, t.name, t.artist_names FROM tracks t WHERE t.id IN (
                           SELECT track_id FROM library WHERE user_id = ? AND removed_at IS NULL
                           UNION SELECT track_id FROM plays WHERE user_id = ?)""", (user_id, user_id)):
        names = jloads(r["artist_names"], [])
        if names:
            keys.setdefault((norm(names[0]), norm_title(r["name"])), set()).add(r["id"])
    dup = []
    pool = fetchall("""SELECT d.track_id, t.name, t.artist_names FROM discovery d JOIN tracks t ON t.id = d.track_id
                       WHERE d.user_id = ? AND d.status IN ('active', 'resting')""", (user_id,))
    # Deux éditions d'un même titre dans le pool (« Starlight » et « Starlight
    # - Live at Rome ») : on garde la plus simple (le titre sans suffixe)
    groups = {}
    for r in pool:
        names = jloads(r["artist_names"], [])
        if names:
            groups.setdefault((norm(names[0]), norm_title(r["name"])), []).append(r)
    for g in groups.values():
        if len(g) > 1:
            g.sort(key=lambda r: (norm(r["name"]) != norm_title(r["name"]), len(r["name"] or "")))
            dup += [r["track_id"] for r in g[1:]]
    for r in pool:
        names = jloads(r["artist_names"], [])
        # Autre édition (live, remaster…) d'un titre que tu as liké OU déjà
        # écouté (« Starlight - Live at Rome ») : un doublon déguisé. Pas la
        # découverte elle-même, que tu as pu écouter.
        same = keys.get((norm(names[0]), norm_title(r["name"])), set()) - {r["track_id"]} if names else set()
        if same:
            dup.append(r["track_id"])
    executemany("UPDATE discovery SET status = 'duplicate', status_at = ? WHERE user_id = ? AND track_id = ?",
                [(now_iso(), user_id, t) for t in dup])
    # Déjà écouté souvent sans like (≥ 3 fois en 18 mois) : pas une découverte.
    # Le titre reste proposable, comme « déjà écouté » (cf. engine/data.py).
    from engine.data import HEARD_DAYS, HEARD_MIN_PLAYS
    from datetime import datetime, timezone, timedelta
    since = (datetime.now(timezone.utc) - timedelta(days=HEARD_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    fam = [r["track_id"] for r in fetchall("""SELECT d.track_id FROM discovery d JOIN plays p
                 ON p.user_id = d.user_id AND p.track_id = d.track_id AND p.played_at >= ?
                 WHERE d.user_id = ? AND d.status IN ('active', 'resting')
                 GROUP BY d.track_id HAVING COUNT(*) >= ?""", (since, user_id, HEARD_MIN_PLAYS))]
    executemany("UPDATE discovery SET status = 'familiar', status_at = ? WHERE user_id = ? AND track_id = ?",
                [(now_iso(), user_id, t) for t in fam])
    return len(dup) + len(fam)


# ------------------------------------------------------- découverte ciblée
_THEMED_SYSTEM = """You are a music discovery guide building ONE playlist. Suggest songs the listener very likely does NOT know, that fit BOTH the requested style and the listening situation, and that sound close to the artists they already love in that style. Prefer lesser-known artists and deep cuts over the most famous hits; never suggest an artist from the known list. Give exact official studio titles (no live, remix, cover). For each song give a 4-8 word French reason naming the loved artist it relates to, e.g. "Dans la lignée de Ghost"."""

_THEMED_SCHEMA = {
    "type": "object",
    "properties": {"songs": {"type": "array", "items": {
        "type": "object",
        "properties": {"artist": {"type": "string"}, "title": {"type": "string"}, "why": {"type": "string"}},
        "required": ["artist", "title", "why"], "additionalProperties": False}}},
    "required": ["songs"], "additionalProperties": False,
}


def themed(sp: Spotify, user_id: str, catalog: dict, family: str, ctx: str, n: int = 10,
           extra: str = "") -> list:
    """Découvertes à la demande pour UNE playlist (style + contexte du jour) :
    le pool n'est plus une liste figée, il se complète là où il manque de quoi
    découvrir. → ids ajoutés au pool (à classer ensuite)."""
    pool = _Pool(user_id)
    aff = catalog["artist_aff"]
    loved = {}
    for t in catalog["tracks"].values():
        f = t.get("f") or {}
        if t["liked"] and (f.get("family") == family or f.get("family2") == family):
            for aid, name in zip(t["artist_ids"][:1], t["artist_names"][:1]):
                loved[name] = max(loved.get(name, 0), aff.get(aid, 0) + 0.05)
    seeds = sorted(loved, key=lambda k: -loved[k])[:12]
    known = sorted({norm(name) for t in catalog["tracks"].values() if t["liked"] for name in t["artist_names"]})
    user = (f"Style: {FAMILY_FR.get(family, family)} ({family})\n"
            f"Situation: {CONTEXTS[ctx]['desc']}\n"
            + (f"Extra wishes: {extra}\n" if extra else "")
            + f"Loved artists in this style: {', '.join(seeds) or 'none yet'}\n"
            f"Known artists (exclude): {', '.join(known[:300])}\n"
            f"Suggest {n + 4} songs.")
    out = llm.structured(config.MODEL_DISCOVERY, _THEMED_SYSTEM, user, _THEMED_SCHEMA, name="themed")
    songs = [s for s in out.get("songs", []) if norm(s["artist"]) not in set(known)]

    def check(s):
        return s, verify_on_spotify(sp, s["artist"], s["title"])
    with ThreadPoolExecutor(6) as ex:
        found = list(ex.map(check, songs[: n + 4]))
    added = []
    for s, st in found:
        if len(added) >= n:
            break
        if st and pool.add(st, "themed", s["why"][:80], family, 0.68):
            added.append(st["id"])
    pool.flush()
    return added


def neighbours(sp: Spotify, user_id: str, anchor: dict, avoid_ids=(), avoid_artists=(), n: int = 8) -> list:
    """Radio « de proche en proche » : les voisins de l'artiste du dernier titre
    gardé (radio d'artiste Deezer), sans passer par le pool de découvertes.
    anchor = {"artist": nom, "artist_id": id Spotify ou None, "dz_artist": id Deezer ou None}.
    Écarte tes likés, tout titre déjà écouté (même une fois) et les artistes
    à éviter (titres passés). → [{"id", "artist", "dz_artist", "why"}]."""
    from ingest.library import store_tracks
    dz = anchor.get("dz_artist")
    if not dz and anchor.get("artist_id"):
        dz = _deezer_artist_id(anchor["artist_id"], anchor.get("artist") or "")
    if not dz and anchor.get("artist"):
        dz = next((str(a["id"]) for a in deezer.search_artist(anchor["artist"])
                   if norm(a.get("name")) == norm(anchor["artist"])), None)
    if not dz:
        return []
    avoid_a = {norm(a) for a in avoid_artists}
    per_artist, cands = {}, []
    for d in deezer.artist_radio(dz):
        name = (d.get("artist") or {}).get("name") or ""
        k = norm(name)
        cap = 1 if k == norm(anchor.get("artist") or "") else 2
        if not name or k in avoid_a or per_artist.get(k, 0) >= cap or _bad_version(d.get("title"), ""):
            continue
        per_artist[k] = per_artist.get(k, 0) + 1
        cands.append(d)
    # L'artiste de départ en dernier : pas deux fois le même artiste d'affilée
    me = norm(anchor.get("artist") or "")
    cands = sorted(cands, key=lambda d: norm((d.get("artist") or {}).get("name")) == me)[: n + 8]

    def check(d):
        return d, verify_on_spotify(sp, d["artist"]["name"], d.get("title_short") or d["title"], d.get("isrc"))
    with ThreadPoolExecutor(6) as ex:
        found = [(d, st) for d, st in ex.map(check, cands) if st]
    ids = [st["id"] for _, st in found]
    if not ids:
        return []
    ph = ",".join("?" * len(ids))
    seen = {r["track_id"] for r in fetchall(
        f"SELECT DISTINCT track_id FROM plays WHERE user_id = ? AND track_id IN ({ph})", [user_id] + ids)}
    seen |= {r["track_id"] for r in fetchall(
        f"SELECT track_id FROM library WHERE user_id = ? AND track_id IN ({ph})", [user_id] + ids)}
    lib_keys = _Pool(user_id).keys
    out = []
    for d, st in found:
        a = (st.get("artists") or [{}])[0].get("name", "")
        if st["id"] in seen or st["id"] in avoid_ids or (norm(a), norm_title(st.get("name"))) in lib_keys:
            continue
        out.append({"id": st["id"], "artist": d["artist"]["name"], "dz_artist": str(d["artist"]["id"]),
                    "name": st.get("name") or "", "why": f"Proche de {anchor.get('artist') or 'ce titre'}", "_t": st})
        if len(out) >= n:
            break
    store_tracks([o.pop("_t") for o in out])  # pour afficher titre et pochette
    return out


def _hygiene(user_id: str, catalog: dict):
    """- Découverte likée depuis → 'adopted' (signal d'appréciation explicite).
    - Proposée 3 fois sans jamais être écoutée → 'resting' (pas un rejet :
      elle revient au bout de 45 jours)."""
    now = now_iso()
    execute("""UPDATE discovery SET status = 'adopted', status_at = ? WHERE user_id = ? AND status != 'adopted'
               AND track_id IN (SELECT track_id FROM library WHERE user_id = ? AND removed_at IS NULL)""",
            (now, user_id, user_id))
    dedupe(user_id)
    # Une proposition ne compte comme « ignorée » que si l'écoute de la
    # playlist est allée AU-DELÀ de sa position : un titre jamais atteint
    # (playlist pas finie, ou pas lancée) est neutre.
    from engine.signals import playlist_reach
    props = fetchall("""SELECT p.playlist_id, p.day, p.track_id, p.position, p.proposed_at, d.status_at
                        FROM proposals p JOIN discovery d ON d.user_id = p.user_id AND d.track_id = p.track_id
                        WHERE p.user_id = ? AND d.status = 'active'
                        AND (p.category IS NULL OR p.category != 'radio')""", (user_id,))
    if props:
        pids = sorted({p["playlist_id"] for p in props})
        ph = ",".join("?" * len(pids))
        plays = fetchall(f"""SELECT track_id, played_at, context_uri FROM plays WHERE user_id = ?
                             AND context_uri IN ({ph})""", (user_id, *[f"spotify:playlist:{x}" for x in pids]))
        heard_any = {r["track_id"] for r in fetchall(
            "SELECT DISTINCT track_id FROM plays WHERE user_id = ?", (user_id,))}
        all_props = fetchall("""SELECT playlist_id, day, track_id, position, proposed_at FROM proposals
                                WHERE user_id = ? AND playlist_id IN (""" + ph + ")", (user_id, *pids))
        reach = playlist_reach(all_props, plays)
        ignored = {}
        for p in props:
            if p["proposed_at"] <= (p["status_at"] or "") or p["track_id"] in heard_any:
                continue
            r = reach.get((p["playlist_id"], p["day"]))
            if r and p["position"] is not None and r["reached"] > p["position"]:
                ignored[p["track_id"]] = ignored.get(p["track_id"], 0) + 1
        rows = [{"track_id": t, "n": n} for t, n in ignored.items()]
    else:
        rows = []
    resting = [r["track_id"] for r in rows if r["n"] >= 3]
    executemany("UPDATE discovery SET status = 'resting', status_at = ? WHERE user_id = ? AND track_id = ?",
                [(now, user_id, t) for t in resting])
    for r in fetchall("SELECT track_id, status_at FROM discovery WHERE user_id = ? AND status = 'resting'", (user_id,)):
        if days_since(r["status_at"]) >= 45:
            # status_at remis à maintenant : seules les propositions futures comptent
            execute("""UPDATE discovery SET status = 'active', status_at = ? WHERE user_id = ? AND track_id = ?""",
                    (now, user_id, r["track_id"]))


def around(sp: Spotify, user_id: str, catalog: dict, seed_tid: str, n: int = 10) -> list:
    """Découvertes pour une playlist autour d'un titre (5.15) : de proche en
    proche, à partir de l'artiste du titre (radio d'artiste Deezer), puis un
    pas plus loin par ses deux premiers voisins. → ids ajoutés au pool."""
    t = catalog["tracks"].get(seed_tid) or {}
    anchor = {"artist": (t.get("artist_names") or [""])[0], "artist_id": (t.get("artist_ids") or [None])[0]}
    if not anchor["artist"]:
        return []
    # D'abord la scène connue en base (marche depuis le serveur, où Deezer
    # est refusé), la radio Deezer en complément quand elle répond (5.23)
    from ingest.scene_fill import widen
    got_scene = widen(sp, user_id, catalog, seed_tid, n, analyse_now=False)
    if len(got_scene) >= n or not deezer.available():
        return got_scene
    n -= len(got_scene)
    pool = _Pool(user_id)
    got = neighbours(sp, user_id, anchor, avoid_ids=pool.existing, n=n)
    for g in list(got[:2]):
        if len(got) >= n:
            break
        got += neighbours(sp, user_id, {"artist": g["artist"], "dz_artist": g["dz_artist"]},
                          avoid_ids=pool.existing | {x["id"] for x in got}, n=max(2, (n - len(got)) // 2 + 1))
    added = []
    for g in got[:n]:
        st = {"id": g["id"], "name": g["name"], "artists": [{"name": g["artist"]}]}
        if pool.add(st, "around", g["why"][:80], anchor["artist"], 0.7):
            added.append(g["id"])
    pool.flush()
    return got_scene + added


def resolve_crawl(sp: Spotify, user_id: str, limit: int = 40) -> dict:
    """Candidats notés la nuit par l'exploration de proche en proche
    (tools/crawl/crawl.py, sur GitHub) → retrouvés sur Spotify → pool de
    découvertes (source 'crawl'). L'IA les classe ensuite (préparation) et
    Essentia les analyse la nuit suivante. Appelé par la collecte horaire."""
    rows = fetchall("""SELECT dz_id, artist, title, isrc, anchor FROM crawl_candidates
                       WHERE user_id = ? AND status = 'new' ORDER BY created_at LIMIT ?""", (user_id, limit))
    if not rows:
        return {"resolved": 0}
    pool = _Pool(user_id)

    def check(r):
        try:
            return r, verify_on_spotify(sp, r["artist"], r["title"], r.get("isrc"))
        except Exception:
            return r, None
    with ThreadPoolExecutor(6) as ex:
        found = list(ex.map(check, rows))
    ids = [st["id"] for _, st in found if st]
    played = set()
    if ids:
        ph = ",".join("?" * len(ids))
        played = {r["track_id"] for r in fetchall(
            f"SELECT DISTINCT track_id FROM plays WHERE user_id = ? AND track_id IN ({ph})", [user_id] + ids)}
    now, added, upd = now_iso(), 0, []
    for r, st in found:
        if st and st["id"] not in played and pool.add(st, "crawl", f"Proche de {r['anchor']}"[:80], r["anchor"], 0.62):
            upd.append(("added", st["id"], now, user_id, r["dz_id"]))
            added += 1
        else:
            upd.append(("skip", st["id"] if st else None, now, user_id, r["dz_id"]))
    pool.flush()
    executemany("""UPDATE crawl_candidates SET status = ?, track_id = ?, resolved_at = ?
                   WHERE user_id = ? AND dz_id = ?""", upd)
    return {"resolved": len(rows), "added": added}
