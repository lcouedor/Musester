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
Elle part toujours d'un titre (5.36 : choisi, sinon ce qui joue sur Spotify,
sinon le dernier écouté) et suit son SON (empreinte audio Essentia +
caractéristiques + genre voisin), pas un moment d'écoute. L'ancrage sur le titre de départ s'allège à mesure que tu
écoutes (la radio suit aussi ce que tu gardes) ; deux skips d'affilée
l'éloignent de ce que tu as passé.
Découvertes : pas de réserve, une promenade de proche en proche — les voisins
(radio d'artiste Deezer) du dernier titre gardé, jamais écoutés, vérifiés sur
Spotify ; un skip fait repartir du titre gardé précédent.
Ce que tu écris (5.36) : une demande en mots, comme pour une playlist
(« musiques de Noël rock »). Écrire de nouveau pendant l'écoute la complète
(« plus énergique », puis « plus doux finalement » : toujours Noël rock) ;
une demande sans rapport la remplace. Le fil est gardé dans `notes`.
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
from engine import rules as R
from engine.compose import pick_replacement, _prepare_pool, _note_bonus, clean_note, measurable, note_ok
from engine.data import cached_catalog
from engine.fit import context_fit, sound_vec, sound_mean, sound_sim
from engine.params import merged
from engine.scene import scene_of
from engine.vocab import CONTEXTS, FAMILY_FR, family_similarity
from services.auth import get_valid_token, get_scopes
from services.spotify import Spotify, SpotifyError
from util import jloads, now_iso, settings_get, state_get, state_set, local_today, norm, norm_title

logger = logging.getLogger(__name__)

RADIO_NAME = "Musester · Radio"
RADIO_DESC = "Musester · mode radio : le titre suivant est choisi pendant que tu écoutes."
LEAD_MIN, LEAD_MAX = 2, 3
SKIP_RATIO = 0.5
TURN_AFTER = 2          # skips d'affilée avant de changer de direction
START_TRACKS = 3
RADIO_SCENE_W = 2.4     # la scène cadre la radio (5.22)
# Mes titres, quelques découvertes (≈ 1 sur 3), moitié, surtout des découvertes
MIXES = {"mine": 0.05, "mix": 0.4, "half": 0.65, "discover": 0.9}
FRESH_LOW, FRESH_MAX_FETCH = 3, 40
NEW_FLOOR = 0.6   # ressemblance sonore minimale d'un titre inconnu au point de départ
# Réglages (5.29), comme pour une playlist depuis un titre ; modifiables
# pendant l'écoute, ils valent pour les titres suivants
SETTINGS = {"scene": ("strict", "near", "open", "any"), "energy": (-1, 0, 1),
            "vocals": ("any", "vocal", "fewer", "instrumental"), "popularity": ("any", "underground", "known")}
DEFAULTS = {"scene": "strict", "energy": 0, "vocals": "any", "popularity": "any"}
# Scène : seuil d'un inconnu, seuil d'un de tes titres, poids de la scène
SCENE_CFG = {"strict": (0.5, 0.35, 3.4), "near": (0.3, 0.15, RADIO_SCENE_W), "open": (0.0, 0.0, 0.8),
             "any": (0.0, 0.0, 0.0)}


def clean_settings(raw: dict = None) -> dict:
    s = dict(DEFAULTS)
    for k, opts in SETTINGS.items():
        v = (raw or {}).get(k)
        if k == "energy":
            try:
                v = int(v)
            except (TypeError, ValueError):
                v = None
        if v in opts:
            s[k] = v
    return s


def _note(st) -> dict:
    """Ce que tu as écrit et les réglages (qui priment), sous la forme
    qu'utilise le moteur, comme pour une playlist depuis un titre."""
    s = {**DEFAULTS, **(st.get("settings") or {})}
    free = st.get("free") or {}
    if s["energy"] == 0 and s["vocals"] == "any" and s["popularity"] == "any" and not free:
        return None
    note = {"prefer_families": [], "avoid_families": [], **free}
    if s["energy"]:
        note["energy_shift"], note["calm"] = s["energy"], s["energy"] < 0 or bool(free.get("calm"))
    if s["vocals"] != "any":
        note["vocals"] = s["vocals"]
    if s["popularity"] != "any":
        note["popularity"] = s["popularity"]
    note["seed_energy"] = st.get("seed_energy")
    if free.get("theme"):
        note["theme_ids"] = st.get("theme_ids") or []
        note["theme_scores"] = st.get("theme_scores") or {}
    elif st.get("ask_scores"):
        note["ask_scores"] = st["ask_scores"]
    return note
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
    ids = [x for x in [st.get("current"), st.get("seed")] + st.get("ahead", []) if x]
    meta = {}
    if ids:
        ph = ",".join("?" * len(ids))
        for r in fetchall(f"SELECT id, name, artist_names, cover_url FROM tracks WHERE id IN ({ph})", ids):
            meta[r["id"]] = {"id": r["id"], "name": r["name"], "artists": jloads(r["artist_names"], []),
                             "cover": r["cover_url"]}
    out.update({
        "context": st.get("context"),
        "context_label": f"D'après « {st.get('seed_label') or 'ton titre'} »",
        "text": st.get("text") or "", "notes": st.get("notes") or [], "retained": retained(st),
        "mix": st.get("mix", "mix"), "seed": st.get("seed"), "seed_label": st.get("seed_label"), "seed_track": meta.get(st.get("seed")),
        "theme": st.get("theme"), "theme_label": FAMILY_FR.get(st.get("theme"), st.get("theme") or ""),
        "energy_shift": st.get("energy_shift", 0), "streak": st.get("streak", 0),
        "current": meta.get(st.get("current")), "ahead": [meta[x] for x in st.get("ahead", []) if x in meta],
        "played": len(st.get("played", [])), "skipped": len(st.get("skipped", [])),
        "turns": st.get("turns", []), "idle": st.get("idle", False), "playlist": st.get("playlist"),
        "settings": st.get("settings") or DEFAULTS,
    })
    return out


# ------------------------------------------------------- ce que tu écris
_THREAD_SYSTEM = """Tu suis une radio musicale guidée par du texte. On te donne les demandes déjà faites, dans l'ordre, puis la nouvelle. Décide si la nouvelle COMPLÈTE la demande en cours (« plus énergique », « moins connu », « sans paroles », « plus doux finalement », « et un peu de jazz ») ou si elle CHANGE de sujet (une demande qui se suffit à elle-même et n'a pas de rapport : « rap des années 90 » après « Noël rock »). Rends mode = 'refine' ou 'new', et request : la demande complète à jour, en une phrase française courte, qui garde tout ce qui tient encore des demandes précédentes et où la plus récente l'emporte en cas de contradiction (« Noël rock » + « plus énergique » + « plus doux finalement » → « musiques de Noël rock, plutôt douces »). Si mode = 'new', request = la nouvelle demande seule. N'ajoute rien qui n'a pas été demandé."""
_THREAD_SCHEMA = {"type": "object", "properties": {"mode": {"type": "string", "enum": ["refine", "new"]},
                                                   "request": {"type": "string"}},
                  "required": ["mode", "request"], "additionalProperties": False}
# Sans l'IA : une phrase qui commence comme une retouche complète la demande
_REFINE_START = ("plus ", "moins ", "encore ", "mais ", "finalement", "un peu ", "pas trop", "sans ", "avec ",
                 "et ", "plutôt ", "trop ", "toujours ", "quand même", "même ")


def merge_thread(notes: list, text: str, current: str = "") -> tuple:
    """(mode, demande à jour) : la nouvelle phrase complète-t-elle le fil ?"""
    text = (text or "").strip()
    if not notes:
        return "new", text
    from services import llm
    try:
        out = llm.structured(config.MODEL_LIGHT, _THREAD_SYSTEM,
                             "Demandes précédentes :\n" + "\n".join(f"- {n}" for n in notes[-6:])
                             + (f"\nDemande en cours (résumé) : {current}" if current else "")
                             + f"\n\nNouvelle demande : {text}", _THREAD_SCHEMA, name="radio_thread")
        if out.get("request"):
            return ("refine" if out.get("mode") == "refine" else "new"), out["request"].strip()[:240]
    except Exception as e:
        logger.info("radio thread merge: %s", e)
    low = text.lower()
    if low.startswith(_REFINE_START) or len(low.split()) <= 2:
        return "refine", f"{current or notes[-1]}, {text}"[:240]
    return "new", text


def retained(st) -> list:
    """« Je retiens : … » — ce qui a été compris de la demande en cours."""
    free = st.get("free")
    if not free:
        return []
    from daily.from_track import understood
    return understood({"notes": {"r": free}}, {"scene": "strict", "discovery": "comfort"})[:-2]


def _apply_text(uid, st, request: str, sp=None, catalog=None, params=None):
    """Interprète la demande à jour (comme pour une playlist) ; un thème :
    ses titres cherchés sur Spotify et les candidats notés par l'IA."""
    from daily.questions import interpret_free_text
    st["text"] = request
    st["free"] = clean_note(interpret_free_text(request) or {}) if request else None
    st["theme_ids"], st["theme_scores"], st["ask_scores"] = [], {}, {}
    st["fresh"] = []  # les voisins prévus suivaient l'ancienne demande
    free = st["free"] or {}
    if request and not free.get("theme") and st.get("seed"):
        # Toute demande, pas seulement un thème (5.51, comme une playlist) :
        # les titres qui sonnent comme le départ sont notés par l'IA
        try:
            from daily import theme
            params = params or merged(settings_get(uid).get("engine"))
            tracks = cached_catalog(uid, params)["tracks"]
            st["ask_scores"] = theme.fit(tracks, _near(tracks, st["seed"], params), request)
        except Exception as e:
            logger.warning("radio request check failed: %s", e)
        return
    if not free.get("theme") or not st.get("seed"):
        return
    from daily import theme
    try:
        params = params or merged(settings_get(uid).get("engine"))
        style = theme.style_of(cached_catalog(uid, params)["tracks"].get(st["seed"]), free)
        ids = theme.find_tracks(sp, uid, free, request=request, style=style) if sp else theme.known_ids(uid, free["theme"])
        catalog = cached_catalog(uid, params)
        tracks = catalog["tracks"]
        st["theme_ids"] = [x for x in ids if x in tracks]
        st["theme_scores"] = theme.score(tracks, st["theme_ids"] + _near(tracks, st["seed"], params),
                                         free["theme"], request, style)
    except Exception as e:
        logger.warning("radio theme failed: %s", e)


def _near(tracks, seed_id, params, k: int = 120) -> list:
    """Les k titres qui sonnent le plus comme le titre de départ."""
    seed = tracks.get(seed_id)
    if not seed or not seed.get("f"):
        return []
    ew = (params.get("audio") or {}).get("emb_weight", 0.5)
    sv = sound_vec(seed)
    return [t["id"] for t in sorted((t for t in tracks.values() if t.get("f")),
                                    key=lambda t: -sound_sim(sound_vec(t), sv, ew))[:k]]


def _checked(uid, st, catalog, picked: list) -> list:
    """Les titres choisis pas encore notés pour ta demande le sont ; ceux
    qui la contredisent sont retirés (5.51)."""
    if not st.get("text") or (st.get("free") or {}).get("theme") or not picked:
        return picked
    sc = st.setdefault("ask_scores", {})
    todo = [t for t in picked if t not in sc]
    if todo:
        from daily import theme
        try:
            sc.update(theme.fit(catalog["tracks"], todo, st["text"]))
        except Exception as e:
            logger.warning("radio request check failed: %s", e)
    return [t for t in picked if sc.get(t, 1) != 0]


def set_text(uid: str, text: str, sp=None) -> dict:
    """Écrire pendant l'écoute : complète la demande en cours ou la remplace.
    Vide : la radio revient au seul son du titre."""
    text = (text or "").strip()[:200]
    with _lock(uid):
        st = _state(uid)
        if not st.get("on"):
            raise RadioError("La radio n'est pas allumée")
    if not text:
        mode, request, notes = "clear", "", []
    else:
        mode, request = merge_thread(st.get("notes") or [], text, st.get("text") or "")
        notes = (st.get("notes") or []) + [text] if mode == "refine" else [text]
    try:
        sp = sp or Spotify(get_valid_token(uid))
    except Exception:
        sp = None
    with _lock(uid):
        st = _state(uid)
        st["notes"] = notes[-8:]
        _apply_text(uid, st, request, sp)
        st["text_mode"] = mode
        _save(uid, st)
    return {**public(uid, st), "text_mode": mode}


# ------------------------------------------------------------- choix
def _intent(uid, st) -> dict:
    return {"contexts": [st.get("context")], "discovery": st.get("discovery", 0.4), "vibe": "auto",
            "energy_shift": st.get("energy_shift", 0), "rules": rules_mod.active(uid)}


def _pick(uid, st, catalog, params, n) -> list:
    """n titres de plus, dans la continuité des derniers titres écoutés (hors
    skips) et du thème du moment."""
    if st.get("seed"):
        out = _checked(uid, st, catalog, _pick_similar(uid, st, catalog, params, n))
        if len(out) < n:  # un tour de plus pour remplacer ce qui contredisait
            out += _checked(uid, st, catalog, [t for t in _pick_similar(uid, st, catalog, params, n - len(out) + 2)
                                               if t not in out])[:n - len(out)]
        return out
    tracks = catalog["tracks"]
    # Radio d'un moment : dès que tu gardes un titre, elle s'y accroche et
    # reste dans sa scène (avant, elle passait d'un genre à l'autre)
    kept = [t for t in st.get("played", []) + [st.get("current")]
            if t and t not in st.get("skipped", []) and t in tracks and tracks[t].get("f")]
    if kept:
        return _pick_similar(uid, {**st, "seed": kept[0]}, catalog, params, n)
    intent = _intent(uid, st)
    # Continuité : ce qui a été écouté, ce qui joue et ce qui est déjà prévu
    seq = st.get("played", []) + [st.get("current")] + st.get("reserve", []) + st.get("ahead", [])
    recent = [t for t in seq if t and t not in st.get("skipped", [])][-8:]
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


def _pick_similar(uid, st, catalog, params, n, rng_seed=None) -> list:
    """Radio à partir d'un titre : les titres qui SONNENT comme lui (et comme
    ce que tu as gardé depuis), dans un genre voisin, pas deux fois le même
    artiste de suite, loin de ce que tu viens de passer."""
    tracks = catalog["tracks"]
    seed = tracks.get(st["seed"])
    if not seed or not seed.get("f"):
        return []
    ctx = st.get("context")
    intent = _intent(uid, st)
    # Tes règles valent aussi pour la radio partie d'un titre (5.34), sauf
    # celles que ce titre contredit (comme pour une playlist)
    rules = R.waived_for([seed], intent.get("rules") or []) if not ctx else (intent.get("rules") or [])
    st["seed_energy"] = seed["f"].get("energy") or 3
    pool = _prepare_pool(catalog, intent, params, st.get("discovery", 0.4))
    ew = (params.get("audio") or {}).get("emb_weight", 0.5)
    sv, sfam = sound_vec(seed), seed["f"].get("family")
    # Cadre : la scène du titre de départ et des derniers titres gardés
    anchors_ = [seed["id"]] + [t for t in st.get("played", []) + [st.get("current")]
                               if t and t not in st.get("skipped", [])][-3:]
    scene = scene_of(catalog, anchors_)
    skipped = st.get("skipped", [])
    seq = [t for t in st.get("played", []) + [st.get("current")] + st.get("reserve", []) + st.get("ahead", []) if t]
    kept = [t for t in seq if t not in skipped and t in tracks and tracks[t].get("f")][-5:]
    rec = sound_mean([sound_vec(tracks[t]) for t in kept]) if kept else None
    sk_vecs = [sound_vec(tracks[t]) for t in skipped[-4:] if t in tracks and tracks[t].get("f")]
    # Énergie des derniers titres passés : plusieurs passés au même niveau,
    # ce niveau recule (5.34)
    sk_en = [tracks[t]["f"].get("energy") or 3 for t in skipped[-4:] if t in tracks and tracks[t].get("f")]
    # Le titre de départ pèse de moins en moins : la radio suit ce que tu gardes
    w_seed = max(0.35, 0.8 - 0.05 * len(st.get("played", [])))
    drift = st.get("drift", 0)
    excluded = set(seq) | set(skipped) | {seed["id"]} | skipped_today(uid, local_today(params.get("tz") or "Europe/Paris"))
    rng = random.Random(rng_seed if rng_seed is not None else int(time.time()) + len(seq))
    mix = st.get("mix", "mix")
    # Une même chanson en plusieurs versions ne passe qu'une fois
    # (reprises comprises : même titre ⇒ même chanson, sauf titres très courts)
    def song(t):
        nt = norm_title(t.get("name"))
        return nt if len(nt) >= 6 else (norm((t.get("artist_names") or [""])[0]), nt)
    used_songs = {song(tracks[t]) for t in seq + [seed["id"]] if t in tracks}
    # Tes titres : likés ou déjà écoutés. Découverte : jamais écoutée (même
    # une fois) et pas déjà dans tes playlists du jour
    known = lambda t: bool(t.get("liked") or t.get("heard"))

    def is_new(t):
        lp = t.get("last_proposed_days")
        return not known(t) and not (t.get("plays_n") or 0) and not (lp is not None and lp < 1)
    cfg = {**DEFAULTS, **(st.get("settings") or {})}
    new_th, known_th, scene_w = SCENE_CFG[cfg["scene"]]
    note = _note(st) or {}
    # Ce qui se mesure dans la demande (énergie, voix, époque…) écarte ce qui
    # n'y répond pas, tant qu'il reste de quoi choisir ; un thème (« Noël »)
    # fait entrer ses titres même loin de la scène et écarte le hors-sujet
    meas = measurable(note)
    strict_note = meas
    th_ids, th_sc = set(note.get("theme_ids") or []), note.get("theme_scores") or {}
    free = bool(note.get("genre_free") or note.get("theme"))

    def on_theme(tid):
        return bool(note.get("theme")) and (tid in th_ids or th_sc.get(tid, 0) >= 2)
    out = []
    in_scene_only = cfg["scene"] not in ("open", "any")
    any_style = cfg["scene"] == "any"
    guard = 0
    while len(out) < n and guard < 3 * n + 2:
        guard += 1
        last_arts = {a for t in (seq + out)[-3:] if t in tracks for a in (tracks[t].get("artist_ids") or [])}
        # Pas plus de 2 titres d'un artiste sur 10 (5.34 : 2 artistes faisaient 40 % de la radio)
        win = {}
        for t in (seq + out)[-9:]:
            for a in (tracks[t].get("artist_ids") or []) if t in tracks else []:
                win[a] = win.get(a, 0) + 1
        last_arts |= {a for a, k in win.items() if k >= 2}
        recent_new = [t for t in (seq + out)[-2:] if t in tracks and is_new(tracks[t])] \
            + [t for t in (seq + out)[-2:] if t in (st.get("fresh_all") or [])]
        # Découvertes : toujours ; un peu des deux : environ un titre sur trois
        last_new = [t for t in (seq + out)[-1:] if t in tracks and is_new(tracks[t])] \
            + [t for t in (seq + out)[-1:] if t in (st.get("fresh_all") or [])]
        want_new = mix == "discover" or (mix == "mix" and not recent_new) or (mix == "half" and not last_new)
        # Les voisins Deezer suivent le son, pas un thème : avec un thème, les
        # découvertes viennent des titres trouvés pour lui
        if want_new and not note.get("theme"):
            fresh = [t for t in st.get("fresh", []) if t not in excluded and t not in out
                     and not (t in tracks and (R.penalty(tracks[t], ctx or "radio", rules)
                                               or any(a in last_arts for a in tracks[t].get("artist_ids") or [])
                                               or (cfg["popularity"] == "underground" and (tracks[t].get("fame") or 0) >= 78)
                                               or (cfg["popularity"] == "known" and (tracks[t].get("fame") or 99) < 35)
                                               or (meas and tracks[t].get("f") and not note_ok(tracks[t]["f"], note, tracks[t]))))]
            if fresh:
                out.append(fresh[0])
                st["fresh"] = [t for t in st.get("fresh", []) if t != fresh[0]]
                continue
        best = []
        for t in pool:
            tid = t["id"]
            if tid in excluded or tid in out or any(a in last_arts for a in (t.get("artist_ids") or [])) \
                    or song(t) in used_songs:
                continue
            if (mix == "mine" and not known(t)) or (want_new and not is_new(t)):
                continue
            ok_note = note_ok(t["f"], note, t) if meas else True
            if strict_note and not ok_note:
                continue
            if note.get("theme") and th_sc.get(tid) == 0:
                continue  # hors sujet selon l'IA
            if (note.get("ask_scores") or {}).get(tid, 1) == 0:
                continue  # contredit ta demande selon l'IA (5.51)
            th = on_theme(tid)
            # Style libre (« le style passe après ta demande ») : ce qui y
            # répond peut venir d'ailleurs que la scène, s'il sonne proche
            loose = th or (free and meas and ok_note)
            fame = t.get("fame")
            if fame is not None and ((cfg["popularity"] == "underground" and fame >= 78)
                                     or (cfg["popularity"] == "known" and fame < 35)):
                continue
            fit = 1.0
            if ctx:
                fit = context_fit(t["f"], ctx, st.get("energy_shift", 0))[0]
                if fit <= 0:
                    continue  # exclu de ce moment
            s_seed = sound_sim(t["_vec"], sv, ew)
            s = w_seed * s_seed + (1 - w_seed) * (sound_sim(t["_vec"], rec, ew) if rec else s_seed)
            fam = 0.0 if any_style else family_similarity(sfam, t["f"].get("family")) * (0.5 if free else 1)
            rep = max([sound_sim(t["_vec"], v, ew) for v in sk_vecs] or [0])
            # Un inconnu doit vraiment ressembler : sinon un de tes titres
            # (ou rien, en attendant les voisins trouvés sur Deezer)
            # Un titre trouvé pour le thème n'a pas à sonner comme le départ
            if want_new and s < (0.0 if th else 0.4 if loose else NEW_FLOOR):
                continue
            sc = scene.get(tid, 0)
            if in_scene_only and not loose and sc < (new_th if want_new else known_th):
                continue  # hors de la scène : seulement s'il ne reste rien
            u = (3.0 * s + 0.8 * fam + 0.35 * t["_base"] + (0.3 * fit if ctx else 0)
                 + scene_w * (sc - 0.4) + (2.2 * _note_bonus(t, note) if note else 0)
                 - R.penalty(t, ctx or "radio", rules)
                 - 0.35 * sum(1 for e in sk_en if abs(e - (t["f"].get("energy") or 3)) < 0.5)
                 - (1.5 + drift) * max(0.0, rep - 0.75) + rng.gauss(0, 0.05))
            best.append((u, tid))
        if not best and mix == "mix" and want_new:
            # Plus de découverte qui colle : un de tes titres plutôt que rien
            st2 = {**st, "mix": "mine"}
            more = _pick_similar(uid, {**st2, "reserve": st.get("reserve", []) + out}, catalog, params, 1, rng_seed)
            if more:
                out.append(more[0])
                continue
        if not best and in_scene_only:
            in_scene_only = False  # la scène est épuisée : on s'en écarte, doucement
            continue
        if not best and strict_note:
            strict_note = False  # plus rien qui réponde à tout : au plus proche
            continue
        if not best:
            break
        best.sort(reverse=True)
        # Un peu de variété : tirage parmi les 4 meilleurs, pondéré
        top = best[:4]
        tid = rng.choices([t for _, t in top], weights=[4, 3, 2, 1][:len(top)])[0]
        out.append(tid)
        used_songs.add(song(tracks[tid]))
    return out


def _turn(uid, st, catalog, params) -> str:
    """Changer de direction : un genre voisin encore jamais essayé dans cette
    session, sinon un cran d'énergie. → description du virage."""
    if st.get("seed"):
        st["drift"] = st.get("drift", 0) + 1
        # Les voisins prévus venaient de ce que tu viens de passer : on repart
        # du dernier titre gardé
        st["fresh"] = []
        return "je m'éloigne de ce que tu as passé"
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
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
                # Le titre de départ, tu l'as choisi : pas une découverte (statistiques)
                [(uid, st.get("playlist") or "radio", t, day, now_iso(), "seed" if t == st.get("seed") else "radio",
                  pos0 + i, st.get("context") or "radio")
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


def _default_seed(uid, sp, tracks) -> str:
    """Pas de titre choisi : ce qui joue sur Spotify, sinon le dernier écouté."""
    try:
        cur = ((sp.playback() or {}).get("item") or {}).get("id")
        if cur:
            return cur
    except SpotifyError:
        pass
    for r in fetchall("SELECT track_id FROM plays WHERE user_id = ? ORDER BY played_at DESC LIMIT 20", (uid,)):
        if (tracks.get(r["track_id"]) or {}).get("f"):
            return r["track_id"]
    return None


def start(uid: str, context: str = None, seed_track: str = None, sp=None, mix: str = "mix", settings: dict = None,
          text: str = "") -> dict:
    """La radio part toujours d'un titre (5.36) ; plus de moment d'écoute."""
    settings = clean_settings(settings)
    mix = mix if mix in MIXES else "mix"
    if missing_scopes(uid):
        raise RadioError("Reconnecte Spotify pour autoriser le mode radio (lecture et file d'attente).")
    params = merged(settings_get(uid).get("engine"))
    day = local_today(params.get("tz") or "Europe/Paris")
    sp = sp or Spotify(get_valid_token(uid))
    catalog = cached_catalog(uid, params)
    seed_track = seed_track or _default_seed(uid, sp, catalog["tracks"])
    if not seed_track:
        raise RadioError("Choisis un titre de départ (ou lance un titre sur Spotify).")
    if not (catalog["tracks"].get(seed_track) or {}).get("f"):
        # Un titre pris n'importe où sur Spotify : classé tout de suite
        from daily.from_track import ensure_track
        from engine.data import invalidate
        try:
            ensure_track(sp, uid, seed_track)
        except Exception as e:
            logger.warning("radio seed: %s", e)
        invalidate(uid)
        catalog = cached_catalog(uid, params)
    seed = catalog["tracks"].get(seed_track)
    if not seed or not seed.get("f"):
        raise RadioError("Ce titre n'est pas encore classé : réessaie dans un instant.")
    text = (text or "").strip()[:200]
    with _lock(uid):
        # Lui d'abord, puis ceux qui sonnent comme lui (et ce que tu as écrit)
        st = {"on": True, "context": None, "theme": seed["f"].get("family") or "pop",
              "energy_shift": settings["energy"], "settings": settings, "discovery": MIXES[mix],
              "mix": mix, "fresh": [], "fresh_all": [], "fresh_meta": {}, "fresh_fetches": 0,
              "seed": seed["id"], "seed_label": seed["name"], "notes": [text] if text else [],
              "drift": 0,
              "started_at": now_iso(), "played": [], "ahead": [], "reserve": [], "current": seed["id"],
              "skipped": [], "streak": 0, "turns": [], "tried": [], "day": day}
        if text:
            _apply_text(uid, st, text, sp, params=params)
            catalog = cached_catalog(uid, params)
        first = [seed["id"]] + _pick_similar(uid, st, catalog, params, START_TRACKS - 1)
        st["reserve"] = list(first[1:])
        st["last"] = {"id": first[0], "progress": 0, "ts": time.time(), "duration": _dur(catalog, first[0])}
        try:
            sid = _slot(uid, sp)
            st["playlist"] = sid
            sp.replace_items(sid, first)
            sp.play_context(f"spotify:playlist:{sid}")
        except SpotifyError as e:
            raise RadioError(_friendly(e))
        _record(uid, st, first, day)
        # Découvertes : les voisins du titre de départ tout de suite (Deezer,
        # quelques secondes), pour que la file en commence déjà
        if st.get("mix") in ("discover", "mix"):
            _maybe_fetch_fresh(uid, st, sp, sync=True)
        # La file passe avant la suite de la playlist : 3 titres d'avance
        _queue(uid, st, sp, _pick(uid, st, catalog, params, LEAD_MAX), day)
        _maybe_fetch_fresh(uid, st, sp)
        _save(uid, st)
    return public(uid, st)


def update_settings(uid: str, raw: dict) -> dict:
    """Changer les réglages pendant l'écoute : valent dès les titres suivants
    (les 2-3 déjà dans la file Spotify y restent : on ne peut pas les retirer)."""
    with _lock(uid):
        st = _state(uid)
        if not st.get("on"):
            raise RadioError("La radio n'est pas allumée")
        cur = st.get("settings") or DEFAULTS
        new = clean_settings({**cur, **(raw or {})})
        mix = (raw or {}).get("mix")
        if mix in MIXES and mix != st.get("mix"):
            st["mix"], st["discovery"] = mix, MIXES[mix]
            st["fresh"] = []
        if new["energy"] != cur.get("energy"):
            st["energy_shift"] = new["energy"]
        st["settings"] = new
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


def _anchor(st, catalog) -> dict:
    """D'où repartir : le dernier titre gardé (ni passé ni en attente), sinon
    le titre de départ. C'est ce qui fait avancer la radio de proche en proche."""
    tracks, meta = catalog["tracks"], st.get("fresh_meta", {})
    kept = [t for t in st.get("played", []) + [st.get("current")] if t and t not in st.get("skipped", [])]
    for tid in reversed(kept):
        if tid in meta:
            return {"artist": meta[tid]["artist"], "dz_artist": meta[tid].get("dz_artist")}
        t = tracks.get(tid)
        if t and t.get("artist_ids"):
            return {"artist": (t.get("artist_names") or [""])[0], "artist_id": t["artist_ids"][0]}
    t = tracks.get(st.get("seed")) or {}
    return {"artist": (t.get("artist_names") or [""])[0], "artist_id": (t.get("artist_ids") or [None])[0]}


def _fetch_fresh(uid, st, sp, catalog):
    """Voisins du dernier titre gardé → st["fresh"] (file des découvertes)."""
    from ingest.discovery import neighbours
    tracks = catalog["tracks"]
    avoid_artists = set()
    for t in st.get("skipped", [])[-4:]:
        if t in st.get("fresh_meta", {}):
            avoid_artists.add(st["fresh_meta"][t]["artist"])
        elif t in tracks:
            avoid_artists |= set(tracks[t].get("artist_names") or [])
    used = set(st.get("played", [])) | set(st.get("ahead", [])) | set(st.get("fresh_all", [])) | {st.get("current")}
    got = neighbours(sp, uid, _anchor(st, catalog), avoid_ids=used, avoid_artists=avoid_artists)
    st["fresh"] = st.get("fresh", []) + [g["id"] for g in got]
    st["fresh_all"] = st.get("fresh_all", []) + [g["id"] for g in got]
    st.setdefault("fresh_meta", {}).update({g["id"]: {"artist": g["artist"], "dz_artist": g["dz_artist"]} for g in got})
    return got


def _maybe_fetch_fresh(uid, st, sp, sync=False):
    """Radio à partir d'un titre, avec découvertes : on va chercher les voisins
    du dernier titre gardé (en arrière-plan, sauf au démarrage)."""
    busy = st.get("fresh_busy")
    busy = busy and time.time() - (busy if isinstance(busy, (int, float)) else 0) < 120
    if not st.get("seed") or st.get("mix", "mix") == "mine" or busy \
            or len(st.get("fresh", [])) >= FRESH_LOW or st.get("fresh_fetches", 0) >= FRESH_MAX_FETCH:
        return
    st["fresh_fetches"] = st.get("fresh_fetches", 0) + 1
    params = merged(settings_get(uid).get("engine"))
    if sync:
        try:
            _fetch_fresh(uid, st, sp, cached_catalog(uid, params))
        except Exception as e:
            logger.warning("radio neighbours failed: %s", e)
        return
    st["fresh_busy"] = time.time()
    seed = st["seed"]

    def run():
        with _lock(uid):
            cur = _state(uid)
            if cur.get("seed") != seed or not cur.get("on"):
                return
            try:
                _fetch_fresh(uid, cur, sp, cached_catalog(uid, params))
            except Exception as e:
                logger.warning("radio neighbours failed: %s", e)
            cur["fresh_busy"] = False
            _save(uid, cur)
    threading.Thread(target=run, daemon=True, name="radio-fresh").start()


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
        _maybe_fetch_fresh(uid, st, sp)
        _save(uid, st)
        return public(uid, st)
