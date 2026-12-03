"""Mode radio : Musester choisit le titre suivant pendant que tu écoutes.

Spotify ne permet ni de lire ni de modifier finement la file d'attente : on
ne peut qu'y AJOUTER des titres. Le moteur garde donc une petite avance (2-3
titres choisis à l'avance), pour pouvoir changer de direction vite.

Fonctionnement (piloté par l'app ouverte, qui appelle `tick` toutes les
~20 s : l'instance serveur peut dormir, l'app non) :
- démarrage : l'emplacement Spotify « Musester · Radio » reçoit 3 titres de
  départ et la lecture est lancée dessus ; puis 2-3 titres en file ;
- à chaque changement de titre : écouté moins de la moitié → skip (enregistré
  dans `skips`, il nourrit la fatigue comme les autres) ;
- 2 skips d'affilée → changement de direction : un genre voisin, ou un cran
  d'énergie en plus ou en moins ;
- la file est complétée dès qu'il reste moins de 2 titres d'avance.
Si tu lances autre chose sur Spotify, la radio se met en veille (elle
n'ajoute rien à la file tant que ce n'est pas l'un de ses titres qui joue).

Nécessite Spotify Premium et les autorisations user-read-playback-state /
user-modify-playback-state.
"""
import logging
import random
import threading
import time
from datetime import datetime, timezone

import config
from daily import rules as rules_mod
from daily.edit import skipped_today
from db import fetchone, fetchall, execute, executemany
from engine.compose import compose_day, pick_replacement
from engine.data import cached_catalog
from engine.fit import context_fit
from engine.params import merged
from engine.vocab import CONTEXTS, FAMILY_FR, family_similarity
from services.auth import get_valid_token, get_scopes
from services.spotify import Spotify, SpotifyError
from util import jdumps, jloads, now_iso, settings_get, state_get, state_set, local_today

logger = logging.getLogger(__name__)

RADIO_NAME = "Musester · Radio"
RADIO_DESC = "Musester · mode radio : le titre suivant est choisi pendant que tu écoutes."
LEAD_MIN, LEAD_MAX = 2, 3
SKIP_RATIO = 0.5
TURN_AFTER = 2          # skips d'affilée avant de changer de direction
START_TRACKS = 3
_locks = {}
_locks_guard = threading.Lock()


class RadioError(Exception):
    pass


def _lock(uid):
    with _locks_guard:
        return _locks.setdefault(uid, threading.Lock())


def missing_scopes(uid: str) -> list:
    have = get_scopes(uid)
    return [s for s in config.RADIO_SCOPE if s not in have]


def _friendly(e: SpotifyError) -> str:
    msg = (str(e) or "").lower()
    if e.status == 403 or "premium" in msg:
        return "Le mode radio nécessite Spotify Premium."
    if e.status == 404 or "no active device" in msg:
        return "Aucun appareil Spotify actif : lance la lecture de n'importe quel titre sur ton téléphone ou ton ordinateur, puis réessaie."
    if e.status == 401:
        return "Reconnecte Spotify pour autoriser le mode radio."
    return f"Spotify : {e}"


# ------------------------------------------------------------------ état
def _state(uid) -> dict:
    return state_get(uid, "radio") or {}


def _save(uid, st):
    state_set(uid, "radio", st)


def public(uid, st=None) -> dict:
    st = st if st is not None else _state(uid)
    out = {"on": bool(st.get("on")), "missing_scopes": missing_scopes(uid)}
    if not st:
        return out
    ids = [x for x in [st.get("current")] + st.get("ahead", []) if x]
    meta = {}
    if ids:
        ph = ",".join("?" * len(ids))
        for r in fetchall(f"SELECT id, name, artist_names, cover_url FROM tracks WHERE id IN ({ph})", ids):
            meta[r["id"]] = {"id": r["id"], "name": r["name"], "artists": jloads(r["artist_names"], []),
                             "cover": r["cover_url"]}
    out.update({
        "context": st.get("context"), "context_label": CONTEXTS.get(st.get("context"), {}).get("label", ""),
        "theme": st.get("theme"), "theme_label": FAMILY_FR.get(st.get("theme"), st.get("theme") or ""),
        "energy_shift": st.get("energy_shift", 0), "streak": st.get("streak", 0),
        "current": meta.get(st.get("current")), "ahead": [meta[x] for x in st.get("ahead", []) if x in meta],
        "played": len(st.get("played", [])), "skipped": len(st.get("skipped", [])),
        "turns": st.get("turns", []), "idle": st.get("idle", False), "playlist": st.get("playlist"),
    })
    return out


# ------------------------------------------------------------- choix
def _intent(uid, st) -> dict:
    return {"contexts": [st["context"]], "discovery": st.get("discovery", 0.4), "vibe": "auto",
            "energy_shift": st.get("energy_shift", 0), "rules": rules_mod.active(uid)}


def _pick(uid, st, catalog, params, n) -> list:
    """n titres de plus, dans la continuité des derniers titres écoutés (hors
    skips) et du thème du moment."""
    tracks = catalog["tracks"]
    intent = _intent(uid, st)
    recent = [t for t in (st.get("played", []) + st.get("ahead", []))[-8:] if t not in st.get("skipped", [])]
    excluded = set(st.get("played", [])) | set(st.get("ahead", [])) | set(st.get("skipped", [])) \
        | set(st.get("reserve", [])) | {st.get("current")} \
        | skipped_today(uid, local_today(params.get("tz") or "Europe/Paris"))
    out = []
    for i in range(n):
        tid, _ex = pick_replacement(catalog, intent, params, st["context"], st.get("theme") or "pop",
                                    recent + out, excluded=excluded | set(out), seed=len(excluded) + i + int(time.time()))
        if not tid:
            break
        out.append(tid)
    return [t for t in out if t in tracks]


def _turn(uid, st, catalog, params) -> str:
    """Changer de direction : un genre voisin encore jamais essayé dans cette
    session, sinon un cran d'énergie. → description du virage."""
    tracks = catalog["tracks"]
    ctx, cur = st["context"], st.get("theme") or "pop"
    tried = set(st.get("tried", [])) | {cur}
    counts = {}
    for t in tracks.values():
        f = t.get("f")
        if not f or not f.get("family") or f["family"] == "other":
            continue
        if context_fit(f, ctx, st.get("energy_shift", 0))[0] >= params["fit_threshold"]:
            counts[f["family"]] = counts.get(f["family"], 0) + 1
    cands = [(fam, n * family_similarity(cur, fam)) for fam, n in counts.items()
             if fam not in tried and n >= 8 and 0.35 <= family_similarity(cur, fam) < 1]
    if cands:
        fam = max(cands, key=lambda x: x[1])[0]
        st["theme"] = fam
        st["tried"] = sorted(tried | {fam})
        return f"vers {FAMILY_FR.get(fam, fam)}"
    # Plus de genre voisin : on joue sur l'énergie (à l'opposé des skips)
    sk = [tracks[t]["f"].get("energy") or 3 for t in st.get("skipped", [])[-TURN_AFTER:]
          if t in tracks and tracks[t].get("f")]
    e = st.get("energy_shift", 0)
    e = max(-1, e - 1) if sk and sum(sk) / len(sk) >= 3 else min(1, e + 1)
    if e == st.get("energy_shift", 0):
        e = 0 if e else (1 if not sk or sum(sk) / len(sk) < 3 else -1)
    st["energy_shift"] = e
    st["tried"] = [cur]
    return {-1: "plus calme", 0: "énergie normale", 1: "plus d'énergie"}[e]


def _record(uid, st, tids, day):
    """Propositions (mémoire de répétition), comme une playlist du jour."""
    pos0 = len(st.get("played", [])) + len(st.get("ahead", []))
    executemany("""INSERT INTO proposals (user_id, playlist_id, track_id, day, proposed_at, category, position, context)
                   VALUES (?, ?, ?, ?, ?, 'radio', ?, ?) ON CONFLICT DO NOTHING""",
                [(uid, st.get("playlist") or "radio", t, day, now_iso(), pos0 + i, st["context"])
                 for i, t in enumerate(tids)])


# ----------------------------------------------------------- démarrage
def _slot(uid, sp) -> str:
    row = fetchone("SELECT spotify_id FROM managed_playlists WHERE user_id = ? AND status = 'radio'", (uid,))
    if row:
        try:
            sp.update_details(row["spotify_id"], name=RADIO_NAME, description=RADIO_DESC)
            return row["spotify_id"]
        except SpotifyError as e:
            if e.status != 404:
                raise
            execute("UPDATE managed_playlists SET status = 'gone', deleted_at = ? WHERE spotify_id = ?",
                    (now_iso(), row["spotify_id"]))
    pl = sp.create_playlist(uid, RADIO_NAME, RADIO_DESC)
    execute("""INSERT INTO managed_playlists (spotify_id, user_id, day, context, name, status, regen_count,
               created_at, updated_at, sync_status) VALUES (?, ?, ?, 'radio', ?, 'radio', 0, ?, ?, 'ok')""",
            (pl["id"], uid, local_today("Europe/Paris"), RADIO_NAME, now_iso(), now_iso()))
    return pl["id"]


def start(uid: str, context: str, seed_track: str = None, sp=None) -> dict:
    if context not in CONTEXTS:
        raise RadioError("Contexte inconnu")
    if missing_scopes(uid):
        raise RadioError("Reconnecte Spotify pour autoriser le mode radio (lecture et file d'attente).")
    params = merged(settings_get(uid).get("engine"))
    day = local_today(params.get("tz") or "Europe/Paris")
    sp = sp or Spotify(get_valid_token(uid))
    catalog = cached_catalog(uid, params)
    with _lock(uid):
        intent = {"contexts": [context], "discovery": 0.4, "vibe": "auto", "rules": rules_mod.active(uid)}
        if seed_track and seed_track in catalog["tracks"] and catalog["tracks"][seed_track].get("f"):
            intent["seed"] = {"kind": "track", "id": seed_track}
        plan = compose_day(catalog, intent, params, seed=int(time.time()),
                           banned={"*": skipped_today(uid, day)})[0]
        if not plan["tracks"]:
            raise RadioError("Aucun titre ne convient à ce moment pour l'instant.")
        first = plan["tracks"][:START_TRACKS]
        st = {"on": True, "context": context, "theme": plan["theme"], "energy_shift": 0, "discovery": 0.4,
              "started_at": now_iso(), "played": [], "ahead": [], "reserve": list(first[1:]), "current": first[0],
              "skipped": [], "streak": 0, "turns": [], "tried": [plan["theme"]], "day": day,
              "last": {"id": first[0], "progress": 0, "ts": time.time(), "duration": _dur(catalog, first[0])}}
        try:
            sid = _slot(uid, sp)
            st["playlist"] = sid
            sp.replace_items(sid, first)
            sp.play_context(f"spotify:playlist:{sid}")
        except SpotifyError as e:
            raise RadioError(_friendly(e))
        _record(uid, st, first, day)
        # La file passe avant la suite de la playlist : 3 titres d'avance
        _queue(uid, st, sp, _pick(uid, st, catalog, params, LEAD_MAX), day)
        _save(uid, st)
    return public(uid, st)


def stop(uid: str) -> dict:
    st = _state(uid)
    st["on"] = False
    _save(uid, st)
    return public(uid, st)


def _dur(catalog, tid):
    return (catalog["tracks"].get(tid) or {}).get("duration_ms") or 200000


def _queue(uid, st, sp, tids, day):
    """Ajoute à la file Spotify (seule opération possible sur la file)."""
    done = []
    for t in tids:
        try:
            sp.add_to_queue(t)
            done.append(t)
        except SpotifyError as e:
            logger.info("radio queue failed: %s", e)
            break
    if done:
        _record(uid, st, done, day)
        st["ahead"] = st.get("ahead", []) + done


# ---------------------------------------------------------------- tick
def tick(uid: str, sp=None, now: float = None) -> dict:
    """Appelé par l'app toutes les ~20 s pendant que la radio est allumée."""
    st = _state(uid)
    if not st.get("on"):
        return public(uid, st)
    now = now or time.time()
    params = merged(settings_get(uid).get("engine"))
    day = local_today(params.get("tz") or "Europe/Paris")
    sp = sp or Spotify(get_valid_token(uid))
    with _lock(uid):
        st = _state(uid)
        try:
            pb = sp.playback()
        except SpotifyError as e:
            return {**public(uid, st), "error": _friendly(e)}
        item = (pb or {}).get("item") or {}
        cur = item.get("id")
        ours = set(st.get("played", [])) | set(st.get("ahead", [])) | set(st.get("reserve", [])) | {st.get("current")}
        ctx_uri = ((pb or {}).get("context") or {}).get("uri") or ""
        mine = cur in ours or (st.get("playlist") and ctx_uri.endswith(st["playlist"]))
        if not cur or not mine:
            st["idle"] = True  # autre chose joue (ou rien) : on n'ajoute rien
            _save(uid, st)
            return public(uid, st)
        st["idle"] = False
        catalog = cached_catalog(uid, params)
        last = st.get("last") or {}
        progress = pb.get("progress_ms") or 0
        if cur != last.get("id"):
            # Changement de titre : combien du précédent a été écouté ?
            prev = last.get("id")
            if prev:
                ended_at = now - progress / 1000
                listened = (last.get("progress") or 0) + max(0.0, ended_at - (last.get("ts") or now)) * 1000
                dur = last.get("duration") or _dur(catalog, prev)
                listened = min(listened, dur)
                if listened < SKIP_RATIO * dur:
                    st["skipped"] = st.get("skipped", []) + [prev]
                    st["streak"] = st.get("streak", 0) + 1
                    execute("""INSERT INTO skips (user_id, track_id, at, listened_ms, source) VALUES (?, ?, ?, ?, 'radio')
                               ON CONFLICT DO NOTHING""",
                            (uid, prev, datetime.fromtimestamp(ended_at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                             int(listened)))
                else:
                    st["streak"] = 0
                if prev not in st.get("played", []):
                    st["played"] = st.get("played", []) + [prev]
            st["current"] = cur
            st["ahead"] = [t for t in st.get("ahead", []) if t != cur]
            st["last"] = {"id": cur, "progress": progress, "ts": now,
                          "duration": item.get("duration_ms") or _dur(catalog, cur)}
            if st.get("streak", 0) >= TURN_AFTER:
                what = _turn(uid, st, catalog, params)
                st["turns"] = (st.get("turns", []) + [{"at": now_iso(), "to": what}])[-5:]
                st["streak"] = 0
        else:
            st["last"] = {**last, "progress": progress, "ts": now}

        # Avance dans la file : nos titres encore à venir
        try:
            q = [i.get("id") for i in sp.user_queue()]
            ahead = [t for t in st.get("ahead", []) if t in q]
            st["ahead"] = ahead
        except SpotifyError:
            ahead = st.get("ahead", [])
        # Petite avance (la file ne peut pas être modifiée) : on complète
        # jusqu'à 3 dès qu'il en reste moins de 2
        if len(ahead) < LEAD_MIN:
            _queue(uid, st, sp, _pick(uid, st, catalog, params, LEAD_MAX - len(ahead)), day)
        _save(uid, st)
        return public(uid, st)
