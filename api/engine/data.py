"""Chargement depuis la base du catalogue consommé par le moteur (seule partie
du moteur qui fait de l'IO). Toutes les données Spotify / IA / humaines sont
ici fusionnées en un dict par morceau ; la classification humaine prime sur
l'IA, sans jamais l'écraser en base.
"""
import logging
import math
import os
import sys
import threading
import time
from datetime import datetime, timezone

from db import fetchall
from engine.waves import detect
from engine import signals as SIG
from engine import audio as AU
from util import jloads, days_since, norm, norm_title

logger = logging.getLogger(__name__)

TERM_W = {"short_term": 1.0, "medium_term": 0.6, "long_term": 0.3}
# « Familier non liké » : au moins 3 écoutes sur les 18 derniers mois. Une
# écoute isolée ancienne ne compte pas : le titre redevient nouveau.
HEARD_DAYS, HEARD_MIN_PLAYS = 548, 3
FEATURES = ["family", "family2", "subgenre", "energy", "valence", "heaviness", "tempo", "vocals",
            "lyrics_focus", "texture", "danceability", "moods", "contexts", "known"]


def resolve_features(ai: dict, overrides: dict, params: dict, audio: dict = None, calib: dict = None) -> tuple:
    """→ (features, meta). meta[feature] = {value, source, confidence, ai_value[, audio_value]}.
    Ordre de priorité : ta correction > audio (là où il fait foi) > IA."""
    conf_map = params["confidence"]
    ai_conf = conf_map.get((ai or {}).get("confidence", "medium"), 0.6)
    if not (ai or {}).get("known", True):
        ai_conf = min(ai_conf, conf_map["low"])
    f, meta = {}, {}
    for k in FEATURES:
        v, src, conf = (ai or {}).get(k), "ai", ai_conf
        o = overrides.get(k)
        if o:
            v, src, conf = o["value"], o["source"], o["confidence"]
        f[k] = v
        meta[k] = {"value": v, "source": src, "confidence": round(conf, 2), "ai_value": (ai or {}).get(k)}
    if isinstance(f.get("contexts"), dict) and overrides:
        # Correction humaine contexte par contexte : clés "ctx:<nom>"
        ctxs = dict(f["contexts"])
        forced = {}
        for k, o in overrides.items():
            if k.startswith("ctx:"):
                ctxs[k[4:]] = o["value"]
                v = o["value"]
                forced[k[4:]] = (3 if v else 0) if isinstance(v, bool) else max(0, min(3, int(v or 0)))
                meta[k] = {"value": o["value"], "source": o["source"], "confidence": o["confidence"],
                           "ai_value": ((ai or {}).get("contexts") or {}).get(k[4:])}
        f["contexts"] = ctxs
        f["_ctx_forced"] = forced
    f["moods"] = f.get("moods") or []
    f["_confidence"] = ai_conf if not overrides else max(ai_conf, min(o["confidence"] for o in overrides.values()))
    if audio and (params.get("audio") or {}).get("use", 1):
        AU.fuse(f, meta, ai, overrides, audio, calib, params)
    return f, meta


def _duels(user_id) -> list:
    """Duels passés (5.22) : [(titre de départ, gagnant, perdant)]."""
    try:
        return [(r["seed_id"], r["winner"], r["loser"]) for r in fetchall(
            "SELECT seed_id, winner, loser FROM duels WHERE user_id = ?", (user_id,))]
    except Exception:
        return []


# Un catalogue construit à la fois (5.47) : deux constructions simultanées
# (préparation + écran) faisaient dépasser la mémoire du serveur
_BUILD_LOCK = threading.Lock()


def _compact(o):
    """Mêmes clés et petites valeurs texte partagées entre les titres (5.60) :
    chaque fiche relue du JSON avait ses propres copies (« subgenres »,
    « energy », « metalcore »…), soit ~1/3 de la mémoire d'une copie."""
    if isinstance(o, dict):
        return {(sys.intern(k) if isinstance(k, str) else k): _compact(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_compact(x) for x in o]
    if isinstance(o, str) and len(o) <= 40:
        return sys.intern(o)
    return o


def load_catalog(user_id: str, params: dict, with_meta: bool = False) -> dict:
    with _BUILD_LOCK:
        return _load_catalog(user_id, params, with_meta)


def _load_catalog(user_id: str, params: dict, with_meta: bool = False) -> dict:
    now = datetime.now(timezone.utc)
    lib = {r["track_id"]: r["added_at"] for r in fetchall(
        "SELECT track_id, added_at FROM library WHERE user_id = ? AND removed_at IS NULL", (user_id,))}
    disc = {r["track_id"]: r for r in fetchall(
        "SELECT track_id, source, reason, seed, quality FROM discovery WHERE user_id = ? AND status = 'active'",
        (user_id,))}

    rows = fetchall("""
        SELECT t.id, t.name, t.artist_ids, t.artist_names, t.album_id, t.album_name, t.duration_ms,
               t.release_date, t.cover_url, t.popularity, a.data AS ai, e.rank AS dz_rank, e.bpm AS bpm, e.language AS lang
        FROM tracks t
        LEFT JOIN track_ai a ON a.track_id = t.id
        LEFT JOIN track_enrich e ON e.track_id = t.id
        WHERE t.id IN (SELECT track_id FROM library WHERE user_id = ? AND removed_at IS NULL)
           OR t.id IN (SELECT track_id FROM discovery WHERE user_id = ? AND status = 'active')
           OR t.id IN (SELECT track_id FROM plays WHERE user_id = ? AND played_at >= ?
                       AND (ms_played IS NULL OR ms_played >= 30000)
                       GROUP BY track_id HAVING COUNT(*) >= ?)
    """, (user_id, user_id, user_id, _iso_days_ago(now, HEARD_DAYS), HEARD_MIN_PLAYS))

    overrides = {}
    for r in fetchall("SELECT track_id, feature, value, source, confidence FROM feature_overrides WHERE user_id = ?",
                      (user_id,)):
        overrides.setdefault(r["track_id"], {})[r["feature"]] = {
            "value": jloads(r["value"]), "source": r["source"], "confidence": r["confidence"]}

    reviewed = {r["track_id"] for r in fetchall("SELECT track_id FROM track_reviews WHERE user_id = ?", (user_id,))}
    # Analyse audio : absente pour un titre → classification IA seule
    audio = AU.load({r["id"] for r in rows})
    AU.center_embeddings(audio)
    calib = AU.calibration(user_id, params) if audio else None

    # Une découverte qui est en fait une autre édition d'un titre liké (autre
    # album, single, remaster…) n'est pas une découverte : on l'écarte.
    liked_keys = set()
    for r in rows:
        if r["id"] in lib:
            names = jloads(r["artist_names"], [])
            if names:
                liked_keys.add((norm(names[0]), norm_title(r["name"])))

    hl = params["plays_half_life_days"]
    plays = fetchall("""SELECT track_id, played_at, context_uri, reason_end, ms_played, source, platform FROM plays
                        WHERE user_id = ? AND played_at >= ?""", (user_id, _iso_days_ago(now, HEARD_DAYS)))
    # Skips déduits, boucles, lectures depuis une playlist Musester
    durs = {r["id"]: r["duration_ms"] for r in fetchall(
        """SELECT id, duration_ms FROM tracks WHERE id IN (SELECT DISTINCT track_id FROM plays
           WHERE user_id = ? AND played_at >= ?)""", (user_id, _iso_days_ago(now, HEARD_DAYS)))}
    slots = {r["spotify_id"]: jloads(r["track_ids"], []) for r in fetchall(
        "SELECT spotify_id, track_ids FROM managed_playlists WHERE user_id = ?", (user_id,))}
    # Tout ce qu'un emplacement a jamais proposé (il change chaque jour) :
    # une écoute « depuis la playlist » d'un titre qui n'y a jamais été,
    # c'est l'autoplay de Spotify après la fin, pas un succès de Musester
    members = {k: set(v) for k, v in slots.items()}
    for r in fetchall("SELECT DISTINCT playlist_id, track_id FROM proposals WHERE user_id = ?", (user_id,)):
        if r["playlist_id"] in members:
            members[r["playlist_id"]].add(r["track_id"])
    sig = SIG.analyze(plays, durs, slots, members) if plays else {}
    # Skips vus en direct (mode radio) : certains, sans déduction
    for r in fetchall("SELECT track_id, at FROM skips WHERE user_id = ? AND at >= ?",
                      (user_id, _iso_days_ago(now, HEARD_DAYS))):
        ts = SIG._ts({"played_at": r["at"]})
        st_ = sig.setdefault(r["track_id"], {"skips": [], "loops": 0, "musester": 0})
        if not any(abs(ts - x) < 600 for x in st_["skips"]):
            st_["skips"].append(ts)
    now_ts = now.timestamp()
    play_ages = {}
    p_decay, p_last, p_36, p_n, p_14 = {}, {}, set(), {}, {}
    for p in plays:
        tid = p["track_id"]
        if p.get("ms_played") is not None and p["ms_played"] < 30000:
            continue  # écoute de moins de 30 s (historique importé) : un skip, pas une écoute
        d = days_since(p["played_at"], now)
        p_decay[tid] = p_decay.get(tid, 0) + 0.5 ** (d / hl)
        p_last[tid] = min(p_last.get(tid, 1e9), d)
        p_n[tid] = p_n.get(tid, 0) + 1
        play_ages.setdefault(tid, []).append(d)
        if d <= 14:
            p_14[tid] = p_14.get(tid, 0) + 1
        if d <= 1.5:
            p_36.add(tid)

    top_t, top_a, top_short = {}, {}, {}
    for r in fetchall("SELECT kind, term, item_id, rank FROM top_items WHERE user_id = ?", (user_id,)):
        v = TERM_W.get(r["term"], 0.3) * (1 - (r["rank"] - 1) / 50)
        tgt = top_t if r["kind"] == "track" else top_a
        tgt[r["item_id"]] = max(tgt.get(r["item_id"], 0), v)
        if r["kind"] == "track" and r["term"] == "short_term":
            top_short[r["item_id"]] = max(top_short.get(r["item_id"], 0), 1 - (r["rank"] - 1) / 50)

    rhl = params["repetition_half_life_days"]
    prop_decay, prop_last, ever = {}, {}, set()
    for r in fetchall("SELECT track_id, proposed_at FROM proposals WHERE user_id = ?", (user_id,)):
        d = days_since(r["proposed_at"], now)
        ever.add(r["track_id"])
        if d <= 60:
            prop_decay[r["track_id"]] = prop_decay.get(r["track_id"], 0) + 0.5 ** (d / rhl)
            prop_last[r["track_id"]] = min(prop_last.get(r["track_id"], 1e9), d)

    prios, labels = {}, {}
    for r in fetchall("SELECT scope, item_id, status, label FROM priorities WHERE user_id = ?", (user_id,)):
        if r["status"] != "normal":
            prios[(r["scope"], r["item_id"])] = r["status"]
            labels[(r["scope"], r["item_id"])] = r["label"] or r["item_id"]

    known = {r["artist_id"] for r in fetchall("SELECT artist_id FROM followed_artists WHERE user_id = ?", (user_id,))}
    for r in fetchall("""SELECT a.artist_ids FROM saved_albums s JOIN albums a ON a.id = s.album_id
                         WHERE s.user_id = ?""", (user_id,)):
        known.update(jloads(r["artist_ids"], []))

    # Souvenir de chaque titre (5.45) : les écoutes anciennes s'effacent
    from engine import familiar as FAM
    fam = FAM.scores(user_id, [r["id"] for r in rows])
    tracks, metas = {}, {}
    artist_plays, artist_likes, artist_fam = {}, {}, {}
    for r in rows:
        tid = r["id"]
        aids = jloads(r["artist_ids"], [])
        liked = tid in lib
        if not liked:
            names = jloads(r["artist_names"], [])
            if names and (norm(names[0]), norm_title(r["name"])) in liked_keys:
                continue
        if liked:
            known.update(aids)
            for a in aids[:2]:
                artist_likes[a] = artist_likes.get(a, 0) + 0.5 ** (days_since(lib[tid], now) / 365)
        fm = fam.get(tid) or {}
        for a in aids[:2]:
            artist_plays[a] = artist_plays.get(a, 0) + p_decay.get(tid, 0)
            artist_fam[a] = artist_fam.get(a, 0) + fm.get("fam", 0)
        ai = jloads(r["ai"])
        au = audio.get(tid)
        f, meta = (resolve_features(ai, overrides.get(tid, {}), params, au, calib) if ai else (None, None))
        f, aids = _compact(f), _compact(aids)
        if f and tid in reviewed:
            # Fiche vérifiée par toi : on fait confiance au classement
            f["_confidence"] = max(f["_confidence"], params["confidence"]["consolidated"])
        t = {
            "id": tid, "name": r["name"], "artist_ids": aids, "artist_names": _compact(jloads(r["artist_names"], [])),
            "album_id": r["album_id"], "album_name": r["album_name"], "duration_ms": r["duration_ms"] or 200000,
            "release_date": r["release_date"], "cover_url": r["cover_url"], "f": f,
            "liked": liked, "added_at": lib.get(tid), "liked_days": days_since(lib[tid], now) if liked else None,
            "plays_decay": p_decay.get(tid, 0), "last_play_days": p_last.get(tid), "played_36h": tid in p_36,
            "top_track": top_t.get(tid, 0), "proposals_decay": prop_decay.get(tid, 0),
            "last_proposed_days": prop_last.get(tid), "ever_proposed": tid in ever,
            "pop": r["popularity"] or None,
            "bpm": r["bpm"], "dz_rank": r["dz_rank"], "lang": r["lang"], "reviewed": tid in reviewed,
            "plays_n": p_n.get(tid, 0), "plays_14d": p_14.get(tid, 0), "top_short": top_short.get(tid, 0),
            "heard": not liked and fm.get("fam", 0) >= FAM.REMEMBERED,
            "fam": round(fm.get("fam", 0), 2),
            "past": {"n": fm["n"], "last": fm["last"][:4]} if not liked and FAM.is_rediscovery(fm) else None,
            "emb": au["emb"] if au and (params.get("audio") or {}).get("use", 1) else None,
            "audio": au["a"] if au else None,
        }
        # Fatigue (demi-vie courte, écoutes + skips) / tolérance propre au titre
        sg = sig.get(tid) or {}
        ages = play_ages.get(tid, [])
        skip_ts = sg.get("skips", [])
        skip_ages = [(now_ts - x) / 86400 for x in skip_ts]
        st = _status(prios, tid, r["album_id"], aids)
        tol = {"must": 9, "favorite": 7}.get(st, 5) * (1 if liked else 0.7)
        fat = SIG.fatigue(ages, skip_ages, sg.get("loops", 0), tol)
        mom = SIG.momentum(ages)
        t.update({"fatigue": fat["penalty"], "momentum": round(mom, 2), "loops": sg.get("loops", 0),
                  "musester_plays": sg.get("musester", 0),
                  "skips_21d": sum(1 for x in sg.get("skips", []) if (now_ts - x) / 86400 <= 21),
                  "phase": SIG.phase(ages, t["liked_days"], fat, mom) if liked or t["heard"] else None})
        if not liked and tid in disc and not t["heard"]:
            d = disc[tid]
            t["disc"] = {"source": d["source"], "reason": d["reason"], "seed": d["seed"],
                         "quality": d["quality"] if d["quality"] is not None else 0.5}
        tracks[tid] = t
        if with_meta and meta:
            metas[tid] = _compact(meta)

    # Notoriété (5.20) : popularité Spotify au niveau de l'artiste (la plus
    # haute de ses titres connus ; par titre, elle varie trop d'une version à
    # l'autre). Sert aux demandes « underground » / « connu ».
    a_pop = {}
    for t in tracks.values():
        if t.get("pop"):
            for a in t["artist_ids"][:1]:
                a_pop[a] = max(a_pop.get(a, 0), t["pop"])
    # Fans Deezer (remplis la nuit) : plus fiables, ils priment quand on les a
    # (≈ 20·log10(fans) − 45 : 19 M fans → 100, 100 k → 55, 5 k → 29)
    for r in fetchall("SELECT id, nb_fan FROM artists WHERE nb_fan IS NOT NULL AND nb_fan > 0"):
        a_pop[r["id"]] = max(0, min(100, round(20 * math.log10(r["nb_fan"]) - 45)))
    for t in tracks.values():
        vals = [a_pop[a] for a in t["artist_ids"] if a in a_pop]
        t["fame"] = max(vals) if vals else t.get("pop")

    # Un artiste beaucoup écouté (récemment) sans like est connu aussi
    known.update(a for a, v in artist_fam.items() if v >= FAM.ARTIST_KNOWN)

    artist_aff = {}
    for a in set(artist_plays) | set(top_a) | set(artist_likes):
        artist_aff[a] = min(1.0, 0.5 * (1 - math.exp(-artist_plays.get(a, 0) / 4))
                            + 0.35 * top_a.get(a, 0)
                            + 0.15 * min(1.0, math.log1p(artist_likes.get(a, 0)) / math.log(15)))

    waves, track_wave = detect([(t, a) for t, a in lib.items()], params, now)
    return {
        "tracks": tracks, "artist_aff": artist_aff, "known_artists": known, "priorities": prios,
        "duels": _duels(user_id),
        "labels": labels, "waves": waves, "track_wave": track_wave,
        "wave_weight": {w["id"]: w["weight"] for w in waves}, "meta": metas,
        "calib": calib,
    }


# ------------------------------------------------------------------ cache
# Recharger tout le catalogue coûte cher (toute la bibliothèque + écoutes) :
# la fiche d'un titre réutilise une copie de moins de 10 min, et relit
# directement en base ce qui peut changer à la main (classement, statuts,
# fiche vérifiée). Invalidé après chaque préparation (nouveaux likes).
_CACHE, _CACHE_LOCK, _CACHE_TTL = {}, threading.Lock(), 600
# Au-delà de 10 min, ou après une collecte qui a apporté du neuf, la copie
# est servie telle quelle et reconstruite en arrière-plan (5.50) : les écrans
# ne patientent plus 3 à 5 s le temps de tout relire. Au-delà de 6 h, ou
# pendant les tests, on attend la reconstruction comme avant.
_STALE_MAX = 6 * 3600
_REFRESHING = set()


def cached_catalog(user_id: str, params: dict) -> dict:
    key = (user_id, repr(sorted(params.items())))
    with _CACHE_LOCK:
        hit = _CACHE.get(user_id)
    if hit and hit[0] == key:
        age = time.monotonic() - hit[1]
        if age < _CACHE_TTL and not hit[3]:
            return hit[2]
        if age < _STALE_MAX and not os.getenv("MUSESTER_TESTING"):
            _refresh_later(user_id, params)
            return hit[2]
    return _rebuild(user_id, params)


def _rebuild(user_id: str, params: dict) -> dict:
    key = (user_id, repr(sorted(params.items())))
    cat = load_catalog(user_id, params, with_meta=True)
    with _CACHE_LOCK:
        _CACHE[user_id] = (key, time.monotonic(), cat, False, params)
    return cat


# Générations en cours (5.57) : pendant qu'une génération tient ses propres
# catalogues, aucune reconstruction en arrière-plan ne s'y ajoute (4
# catalogues à la fois dépassaient les 512 Mo de Render) ; la copie périmée
# est servie, reconstruite à la première lecture d'après
_BUSY = {"n": 0}


class busy:
    """Travail lourd en cours (génération, découverte de la collecte) : il
    tient sa propre copie du catalogue. La copie des écrans est lâchée
    pendant ce temps (5.60) : deux ou trois copies de ~50 Mo à la fois
    faisaient dépasser les 512 Mo du serveur. Elle est relue à la demande."""
    def __enter__(self):
        with _CACHE_LOCK:
            _BUSY["n"] += 1
            if not os.getenv("MUSESTER_TESTING"):
                _CACHE.clear()
        trim()

    def __exit__(self, *a):
        with _CACHE_LOCK:
            _BUSY["n"] -= 1
        trim()


def is_busy() -> bool:
    with _CACHE_LOCK:
        return _BUSY["n"] > 0


def trim():
    """Rend au système la mémoire libérée (glibc la garde sinon)."""
    import gc
    gc.collect()
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:
        pass  # macOS en local : sans objet


def reload(user_id: str, params: dict, old: dict = None) -> dict:
    """Relit le catalogue en libérant d'abord l'ancien (vidé sur place : la
    fonction appelante qui le tient encore ne garde plus qu'un dict vide)."""
    if old is not None:
        old.clear()
        trim()
    return load_catalog(user_id, params)


def _refresh_later(user_id: str, params: dict):
    with _CACHE_LOCK:
        if user_id in _REFRESHING or _BUSY["n"]:
            return
        _REFRESHING.add(user_id)

    def go():
        try:
            _rebuild(user_id, params)
        except Exception as e:
            logger.warning("catalog refresh failed: %s", e)
        finally:
            with _CACHE_LOCK:
                _REFRESHING.discard(user_id)
    threading.Thread(target=go, daemon=True, name="catalog-refresh").start()


def invalidate(user_id: str):
    """Données changées : en test la copie est jetée ; sinon elle est marquée
    périmée et reconstruite tout de suite en arrière-plan si l'app s'en sert."""
    with _CACHE_LOCK:
        hit = _CACHE.get(user_id)
        if not hit or os.getenv("MUSESTER_TESTING"):
            _CACHE.pop(user_id, None)
            return
        _CACHE[user_id] = (hit[0], hit[1], hit[2], True, hit[4])
    # Plus de reconstruction immédiate (5.57) : la première lecture la lance



def refresh_track(catalog: dict, user_id: str, tid: str, params: dict):
    """Met à jour dans le catalogue (en cache) ce que tu as pu corriger à la
    main sur ce titre : classement, statuts, fiche vérifiée."""
    prios, labels = {}, {}
    for r in fetchall("SELECT scope, item_id, status, label FROM priorities WHERE user_id = ?", (user_id,)):
        if r["status"] != "normal":
            prios[(r["scope"], r["item_id"])] = r["status"]
            labels[(r["scope"], r["item_id"])] = r["label"] or r["item_id"]
    catalog["priorities"], catalog["labels"] = prios, labels
    t = catalog["tracks"].get(tid)
    if not t:
        return
    row = fetchall("SELECT data FROM track_ai WHERE track_id = ?", (tid,))
    ai = jloads(row[0]["data"]) if row else None
    ov = {r["feature"]: {"value": jloads(r["value"]), "source": r["source"], "confidence": r["confidence"]}
          for r in fetchall("SELECT feature, value, source, confidence FROM feature_overrides "
                            "WHERE user_id = ? AND track_id = ?", (user_id, tid))}
    reviewed = bool(fetchall("SELECT 1 AS x FROM track_reviews WHERE user_id = ? AND track_id = ?", (user_id, tid)))
    if ai:
        au = AU.load([tid]).get(tid)
        if au:
            au["emb"] = t.get("emb")  # déjà centrée avec le reste du catalogue
        f, meta = resolve_features(ai, ov, params, au, AU.calibration(user_id, params) if au else None)
        if reviewed:
            f["_confidence"] = max(f["_confidence"], params["confidence"]["consolidated"])
        t["f"] = f
        catalog.setdefault("meta", {})[tid] = meta
    t["reviewed"] = reviewed


def _status(prios, tid, album_id, aids):
    """Statut le plus précis (titre > album > artiste principal), pour la tolérance."""
    return (prios.get(("track", tid)) or prios.get(("album", album_id))
            or (prios.get(("artist", aids[0])) if aids else None) or "normal")


def _iso_days_ago(now, days):
    from datetime import timedelta
    return (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
