"""Composition des playlists de la journée — algorithme déterministe (à graine
près), sans IO, testable indépendamment de Spotify et de l'IA.

Pipeline (brief §11.1) :
1. contextes du jour (déjà décidés dans `intent`)
2. filtrage : fit contexte ≥ seuil, statut « à éviter » exclu
3. score par morceau = signaux personnels + compatibilité contexte + ambiance
4. choix d'une famille-cœur par playlist (cohérence), pondérée par ce que
   tu écoutes en ce moment, différente d'une playlist à l'autre
5. incontournables placés d'abord, dans la playlist compatible la plus adaptée
6. remplissage glouton : à chaque pas on prend le meilleur morceau compte tenu
   de ce qui est DÉJÀ dans la playlist et dans la journée (diversité
   d'artistes, quotas découverte/familiarité, cohérence sonore, doublons)
7. durée : on vise la durée du contexte, on signale si < minimum plutôt que
   de forcer des morceaux incompatibles
"""
import math
import random
import re

from util import norm, norm_title

from engine.fit import (context_fit, vibe_score, universe_of, theme_coherence,
                        sound_vec, sound_mean, sound_sim,
                        sound_fits, sound_profile)
from engine.vocab import universe_affinity
from engine import rules as R
from engine.scene import scene_of
from engine.vocab import (CONTEXTS, FAMILIES, FAMILY_WORD, UNIVERSE_WORD, VIBE_WORD,
                          CONTEXT_MERGE, BASE_CONTEXTS, family_similarity, is_sound, FAMILY_FR)

CATEGORIES = ("familiar", "wave", "rediscovery", "heard", "deep_cut", "new_artist")
CATEGORY_FR = {
    "familiar": "Valeur sûre", "wave": "Like récent", "rediscovery": "Redécouverte",
    "heard": "Déjà écouté", "deep_cut": "Artiste connu, titre nouveau", "new_artist": "Nouvel artiste",
}
# Quota auquel une catégorie est rattachée (« déjà écouté » = familiarité)
QUOTA_OF = {"heard": "familiar"}
_STATUS_RANK = {"avoid": 0, "must": 1, "favorite": 2, "deepen": 3, "normal": 4}


# --------------------------------------------------------------- priorités
def resolve_priority(t: dict, prios: dict) -> tuple:
    """Règle de conflit : le périmètre le plus spécifique l'emporte
    (morceau > album > artiste). Entre plusieurs artistes d'un même morceau,
    « à éviter » ne s'applique que s'il vise l'artiste principal ; sinon le
    statut le plus fort parmi les artistes est retenu."""
    s = prios.get(("track", t["id"]))
    if s:
        return s, "track"
    s = prios.get(("album", t.get("album_id")))
    if s:
        return s, "album"
    best = None
    for i, aid in enumerate(t.get("artist_ids") or []):
        s = prios.get(("artist", aid))
        if not s:
            continue
        if s == "avoid" and i > 0:
            continue
        if s == "avoid":
            return "avoid", "artist"
        if best is None or _STATUS_RANK[s] < _STATUS_RANK[best]:
            best = s
    return (best, "artist") if best else ("normal", None)


# -------------------------------------------------------------- catégories
def category(t: dict, catalog: dict, params: dict) -> str:
    if t.get("liked"):
        ww = catalog["wave_weight"].get(catalog["track_wave"].get(t["id"]), 0)
        if ww >= params["waves"]["recent_threshold"]:
            return "wave"
        rd = params["rediscovery"]
        age = t.get("liked_days", 0)
        unheard = t.get("last_play_days")
        if age >= rd["min_age_days"] and (unheard is None or unheard >= rd["unheard_days"]) \
                and t.get("top_track", 0) < 0.3:
            return "rediscovery"
        return "familiar"
    if t.get("heard"):
        return "heard"
    if any(a in catalog["known_artists"] for a in t.get("artist_ids") or []):
        return "deep_cut"
    return "new_artist"


def category_targets(discovery: float, novelty_factor: float) -> dict:
    d = max(0.0, min(1.0, discovery))
    # 5.25 : plus de nouveaux artistes (≈ 16 % en « équilibré », 29 % en
    # « découvertes ») : ce sont eux que tu écoutes le plus parmi l'inconnu
    new = min(0.6, d * 0.8 * novelty_factor)
    deep = new * (0.5 - 0.3 * d)
    wave = 0.22 * (1 - 0.3 * d)
    redis = 0.16
    fam = max(0.05, 1 - new - wave - redis)
    return {"familiar": fam, "wave": wave, "rediscovery": redis,
            "deep_cut": deep, "new_artist": new - deep}


# ----------------------------------------------------------------- scores
def base_components(t: dict, catalog: dict, params: dict, discovery: float) -> dict:
    """Composantes indépendantes du contexte, chacune ~[0,1]."""
    track_aff = 1 - math.exp(-t.get("plays_decay", 0) / 3)
    art_aff = max([catalog["artist_aff"].get(a, 0) for a in t.get("artist_ids") or []] or [0])
    aff = 0.45 * track_aff + 0.3 * t.get("top_track", 0) + 0.25 * art_aff
    wave = catalog["wave_weight"].get(catalog["track_wave"].get(t["id"]), 0) if t.get("liked") else 0
    status, _scope = t["_prio"]
    prio = {"must": 0.8, "favorite": 0.9, "deepen": 0.45}.get(status, 0.0)
    if status == "deepen" and not t.get("ever_proposed"):
        prio += 0.25  # exploration progressive : titres jamais proposés d'abord
    heard = [x for x in (t.get("last_play_days"), t.get("last_proposed_days")) if x is not None]
    since = min(heard) if heard else t.get("liked_days", 30)
    fresh = (1 - 0.5 ** (since / 21)) if t.get("liked") else 0.5
    rep = min(2.0, t.get("proposals_decay", 0))
    recent = 1.0 if t.get("played_36h") else 0.0
    dq = (t.get("disc") or {}).get("quality", 0)
    # Écoute en boucle et lectures depuis une playlist Musester : signaux
    # positifs forts (aucun like nécessaire)
    aff = min(1.0, aff + 0.15 * min(1.0, t.get("loops", 0) / 3) + 0.1 * min(1.0, t.get("musester_plays", 0) / 3))
    if t.get("disc") and t.get("musester_plays"):
        dq = min(1.0, dq + 0.25)
    if t.get("heard"):
        # Écouté souvent sans like : familier, mais pas un coup de cœur
        aff = max(aff, 0.35 * min(1.0, t.get("plays_n", 0) / 10))
    return {"affinity": aff, "wave": wave, "priority": prio, "freshness": fresh,
            "repetition": rep, "recent_play": recent, "discovery_quality": dq,
            "fatigue": t.get("fatigue", 0.0), "momentum": max(0.0, t.get("momentum", 0.0)),
            "revival": 1.0 if t.get("phase") == "revival" else 0.0}


def base_score(c: dict, params: dict, discovery: float) -> float:
    w = params["weights"]
    fam = 1 - discovery
    return (w["affinity"] * c["affinity"] * (0.6 + 0.8 * fam)
            + w["wave"] * c["wave"]
            + w["priority"] * c["priority"]
            + w["freshness"] * c["freshness"] * (0.5 + discovery)
            - w["repetition"] * c["repetition"] * (0.6 + 0.8 * discovery)
            - w["recent_play"] * c["recent_play"]
            + w["discovery_quality"] * c["discovery_quality"]
            # Lassitude : rien sous le seuil, frein net au-delà ; redescend
            # toute seule quand on arrête d'écouter le titre (rotation)
            - w.get("fatigue", 1.6) * c.get("fatigue", 0)
            + w.get("momentum", 0.3) * c.get("momentum", 0)
            + w.get("revival", 0.3) * c.get("revival", 0))


def preference_score(t: dict, intent: dict) -> float:
    f = t["f"]
    u = universe_of(f)
    s = 0.0
    prefs = intent.get("universes") or []
    if prefs:
        s += 0.5 if u in prefs else -0.2
    if u in (intent.get("avoid_universes") or []):
        s -= 1.0
    fam = f.get("family")
    if fam in (intent.get("prefer_families") or []):
        s += 0.5
    if fam in (intent.get("avoid_families") or []):
        s -= 1.0
    return s


# ------------------------------------------------------------ composition
def merge_contexts(contexts) -> list:
    """Contextes trop proches (trajet ≈ route) → une seule playlist."""
    return list(dict.fromkeys(CONTEXT_MERGE.get(c, c) for c in contexts if c in CONTEXTS))


def compose_day(catalog: dict, intent: dict, params: dict, seed: int = 0,
                today_used: dict = None, today_artists: dict = None, today_themes=None,
                banned: dict = None, soft: dict = None, previous: dict = None) -> list:
    """banned : {contexte: {ids}} — morceaux retirés par la vérification des
    règles (clé "*" = toutes les playlists). previous : {contexte: {ids}} —
    la version qu'on refait (« Refaire ») : ses titres reculent nettement."""
    rng = random.Random(seed)
    rules = intent.get("rules") or []
    banned = banned or {}
    soft = soft or {}
    discovery = float(intent.get("discovery", 0.4))
    vibe = intent.get("vibe", "auto")
    contexts = merge_contexts(intent.get("contexts", []))[: params["max_playlists"]]
    tracks = catalog["tracks"]

    pool = _prepare_pool(catalog, intent, params, discovery)
    def disc_for(ctx):
        return discovery

    # Familles « rares » de ta bibliothèque : leurs titres ne deviennent presque
    # jamais le thème d'une playlist → candidats jokers
    fam_n = {}
    for t in pool:
        if t.get("liked"):
            fam_n[t["f"].get("family")] = fam_n.get(t["f"].get("family"), 0) + 1

    # Playlists autour d'un titre : jugées sur la ressemblance avec ce titre
    sounds = sound_seeds(catalog, intent, contexts)
    ew = (params.get("audio") or {}).get("emb_weight", 0.5)
    # Énergie du ou des titres de départ : « plus intense », « plus calme »
    # se mesurent à partir d'elle
    intent["_seed_energy"] = {c: round(sum(tracks[i]["f"].get("energy") or 3 for i in sd["tracks"] if i in tracks)
                                       / max(1, sum(1 for i in sd["tracks"] if i in tracks)), 2)
                              for c, sd in sounds.items()}

    # Contextes les plus sélectifs d'abord : ils ont le moins d'alternatives
    fits, scenes = {}, {}
    for ctx in contexts:
        fits[ctx] = {}
        if is_sound(ctx) and ctx not in sounds:
            continue
        ban = banned.get(ctx, set()) | banned.get("*", set())
        keep = neighbours(params, plan_note(intent, ctx)) * (3 if sounds.get(ctx, {}).get("scene_mode") == "any" else 1)
        sd_ = sounds.get(ctx) or {}
        cut_mode = sd_.get("scene_mode") or ("near" if sd_.get("solo") else "open")
        # Scène tenue (5.58) : le filtre de scène, plus bas, écarte déjà ce qui
        # n'en est pas ; un cercle de son serré en plus laissait dehors des
        # titres de la scène au son un peu différent (« Time » de Hans Zimmer,
        # 149e voisin de « Darkest Night » pour 120 gardés)
        wide = 2 if is_sound(ctx) and SCENE_CUT.get(cut_mode) else 1
        sfit = note_fits(group_fits(pool, sounds[ctx], ew, keep * wide), pool, plan_note(intent, ctx),
                         sounds[ctx].get("family")) if is_sound(ctx) else None
        if sfit is not None:
            scenes[ctx], sfit = scene_fits(catalog, sounds[ctx], sfit, pool)
            if wide > 1 and not scenes[ctx]:
                # Pas d'index de scène : rien ne filtrera, on garde le cercle habituel
                sfit = note_fits(group_fits(pool, sounds[ctx], ew, keep), pool, plan_note(intent, ctx),
                                 sounds[ctx].get("family"))
                scenes[ctx], sfit = scene_fits(catalog, sounds[ctx], sfit, pool)
        for t in pool:
            if t["id"] in ban:
                continue
            if sfit is not None:
                fit = sfit.get(t["id"], 0)
            else:
                fit, _ = context_fit(t["f"], ctx, intent.get("energy_shift", 0))
            if fit >= params["fit_threshold"]:
                fits[ctx][t["id"]] = fit
        if ctx in scenes:
            # Scène tenue (playlist depuis un titre) : hors scène, on n'entre
            # que pour atteindre le minimum de titres. Mieux vaut une playlist
            # plus courte que des intrus.
            mode = sounds[ctx].get("scene_mode") or ("near" if sounds[ctx].get("solo") else "open")
            cut = SCENE_CUT.get(mode)
            if cut:
                inside = {t: f for t, f in fits[ctx].items() if scenes[ctx].get(t, 0) >= cut}
                # Trop peu pour la durée demandée : plutôt que raccourcir, on
                # élargit d'abord à la scène voisine (5.23), en commençant par
                # les plus proches ; les découvertes y sont bienvenues
                want = round((intent.get("durations", {}).get(ctx) or 60) * 60000 / 215000 * 1.6)
                # On compte les titres qui répondent à la demande (5.34) : une
                # scène de 60 titres dont 15 « plus intenses » ne suffit pas
                # pour 2 h « plus intenses » ; les voisines qui y répondent entrent
                nt = plan_note(intent, ctx)
                # … et que les vérifications suivantes garderont (5.56) : sinon
                # on croyait en avoir assez, et la playlist sortait courte
                ok = (lambda t: note_ok(tracks[t]["f"], nt, tracks[t])
                      and (nt.get("theme_scores") or {}).get(t, 1) > 0
                      and (nt.get("ask_scores") or {}).get(t, 1) > 0
                      and not (nt.get("popularity") == "known" and tracks[t].get("pop") is not None
                               and tracks[t]["pop"] < 25)) \
                    if nt else (lambda t: True)
                n_ok = sum(1 for t in inside if ok(t))
                if n_ok < want:
                    near = sorted((t for t in fits[ctx] if t not in inside
                                   and scenes[ctx].get(t, 0) >= SCENE_CUT_NEAR[mode]),
                                  key=lambda t: (not ok(t), -scenes[ctx].get(t, 0)))
                    inside.update({t: fits[ctx][t] for t in near[:want - n_ok]})
                    # Toujours trop peu (« sans paroles » autour d'un titre
                    # chanté) : hors « Sa scène », ce qui répond à la demande
                    # entre, au plus près du son (5.35)
                    n_ok = sum(1 for t in inside if ok(t))
                    if nt and mode != "strict" and n_ok < want:
                        far_ok = (lambda t: ok(t) and (nt.get("theme_scores") or {}).get(t, 0) >= 2) \
                            if nt.get("theme") else ok
                        far = sorted((t for t in fits[ctx] if t not in inside and far_ok(t)),
                                     key=lambda t: -fits[ctx][t])
                        inside.update({t: fits[ctx][t] for t in far[:want - n_ok]})
                floor = params.get("min_tracks_floor", 15)
                if len(inside) < floor:
                    rest = sorted((t for t in fits[ctx] if t not in inside),
                                  key=lambda t: -(scenes[ctx].get(t, 0) + fits[ctx][t]))
                    inside.update({t: fits[ctx][t] for t in rest[:floor - len(inside)]})
                fits[ctx] = inside
        if ctx in sounds:
            # Le titre de départ en fait toujours partie
            for tid in sounds[ctx]["tracks"]:
                if tid in tracks and tracks[tid].get("_vec") and tid not in ban:
                    fits[ctx][tid] = max(fits[ctx].get(tid, 0), 0.9)
    order = sorted(contexts, key=lambda c: len(fits[c]))

    day_used = dict(today_used or {})
    day_artists = dict(today_artists or {})
    # « À explorer » : distillé, quelques titres inconnus par jour seulement
    explore_n = [sum(1 for tid in day_used if tid in tracks and _exploring(tracks[tid]))]
    plans = {}

    # Thème de chaque playlist : une famille-cœur, distincte des autres du jour
    used_themes = list(today_themes or [])
    for ctx in order:
        disc_for(ctx)
        if ctx in sounds:
            # Thème = la famille du titre de départ (sans éviter celles des
            # autres playlists : c'est le son choisi qui décide)
            ss = sounds[ctx]
            plans[ctx] = _choose_theme(ctx, fits[ctx], tracks, intent, params, rng, vibe, [])
            if ss["family"]:
                plans[ctx]["theme"] = ss["family"]
            plans[ctx]["themes"] = ss["families"] or [plans[ctx]["theme"]]
            note = plan_note(intent, ctx)
            if note:
                # Message (« rock doux ») : genres voulus acceptés et favorisés
                plans[ctx]["note"] = note
                plans[ctx]["themes"] = list(dict.fromkeys(plans[ctx]["themes"] + note_families(note)))
            # Seul un titre que TU as choisi suspend une règle qu'il contredit
            if not ss.get("auto"):
                plans[ctx]["rules"] = R.waived_for([tracks[i] for i in ss["tracks"] if i in tracks], rules)
                # Dit dans la playlist (5.34) : sinon la règle semblait ignorée
                plans[ctx]["waived"] = [r.get("text") or "" for r in rules if r not in plans[ctx]["rules"]
                                        and R.has_criteria(r)]
            plans[ctx]["seed"] = ss
            plans[ctx]["duels"] = duel_memory(catalog, ss)
            if scenes.get(ctx):
                plans[ctx]["scene"] = scenes[ctx]
                plans[ctx]["scene_w"] = scene_weight(ss)
            used_themes.append(plans[ctx]["theme"])
            continue
        plans[ctx] = _choose_theme(ctx, fits[ctx], tracks, intent, params, rng, vibe, used_themes)
        used_themes.append(plans[ctx]["theme"])

    # Incontournables
    must_report = _place_musts(catalog, pool, plans, fits, params)
    for ctx, ss in sounds.items():
        pre = plans[ctx]["pre"]
        for i, m in enumerate(m for m in ss["members"] if m["kind"] == "track" and m["id"] in fits[ctx]):
            if m["id"] in pre:
                pre.remove(m["id"])
            pre.insert(i, m["id"])

    results = []
    for ctx in order:
        plan = plans[ctx]
        plan["soft"] = soft.get(ctx, set())
        plan["previous"] = set((previous or {}).get(ctx) or ())
        res = _fill(ctx, plan, fits[ctx], tracks, intent, params, rng, disc_for(ctx), vibe,
                    day_used, day_artists, fam_n, explore_n)
        for tid in res["tracks"]:
            day_used[tid] = day_used.get(tid, 0) + 1
            for a in tracks[tid].get("artist_ids") or []:
                day_artists[a] = day_artists.get(a, 0) + 1
        res["musts"] = must_report.get(ctx, [])
        hint = ((intent.get("moments") or {}).get(ctx) or {}).get("context")
        if hint:
            res["moment_hint"] = hint
        results.append(res)

    disc_for(None)
    _name_all(results, tracks, vibe)
    results.sort(key=lambda r: contexts.index(r["context"]))
    # « N'allait avec aucune playlist » seulement s'il n'y est vraiment pas :
    # la sélection normale a pu le prendre sans placement garanti
    def present(u):
        for r in results:
            for tid in r["tracks"]:
                t = tracks[tid]
                if (u["scope"] == "track" and tid == u["id"]) or (u["scope"] == "album" and t.get("album_id") == u["id"]) \
                        or (u["scope"] == "artist" and u["id"] in (t.get("artist_ids") or [])):
                    return True
        return False
    unplaced = [u for u in must_report.get("_unplaced", []) if not present(u)]
    for r in results:
        r["unplaced_musts"] = unplaced
    return results


def seed_info(catalog, seed, ctx):
    """Titre de départ → {kind, id, label, context, family, tracks, vec,
    artist} : famille (thème de la playlist) et empreinte sonore."""
    t = catalog["tracks"].get(seed.get("id"))
    if not t or not t.get("f"):
        return None
    fam = t["f"].get("family")
    return {"kind": "track", "id": t["id"], "label": seed.get("label") or "", "context": ctx,
            "family": fam if fam and fam != "other" else None, "tracks": [t["id"]], "vec": sound_vec(t),
            "artist": (t.get("artist_ids") or [None])[0]}


def sound_seeds(catalog, intent, contexts) -> dict:
    """{contexte: infos du titre de départ + profil sonore} pour les
    playlists autour d'un titre."""
    out = {}
    tracks = catalog["tracks"]
    for ctx, s in (intent.get("seeds") or {}).items():
        if ctx not in contexts or not is_sound(ctx):
            continue
        # Plusieurs titres peuvent partager une playlist (5.16) : chacun garde
        # son profil, la playlist puise dans les voisins de chacun
        members = []
        for tid in (s.get("ids") or [s["id"]]):
            m = seed_info(catalog, {**s, "id": tid}, ctx)
            if not m:
                continue
            es = [tracks[i]["f"].get("energy") or 3 for i in m["tracks"]]
            f0 = {"energy": round(sum(es) / len(es))}
            mom = (intent.get("moments") or {}).get(ctx) or (intent.get("notes") or {}).get(ctx)
            if mom:  # moment propre à cette playlist (texte libre à plusieurs moments)
                m["profile"] = sound_profile(f0, m["vec"], intent.get("energy_shift", 0) + mom.get("energy_shift", 0),
                                             {**{k: mom.get(k) for k in ("vocals", "calm") if mom.get(k) not in (None, "any")},
                                              "strict": True})
            else:
                m["profile"] = sound_profile(f0, m["vec"], intent.get("energy_shift", 0), intent.get("moment"))
            if m["kind"] == "track":
                m["label"] = short_title(tracks[m["id"]]["name"])
            members.append(m)
        if not members:
            continue
        sd = dict(members[0])
        sd["members"] = members
        sd["tracks"] = [i for m in members for i in m["tracks"]]
        sd["labels"] = [m["label"] for m in members]
        sd["families"] = list(dict.fromkeys(m["family"] for m in members if m["family"]))
        sd["auto"] = bool(s.get("auto"))
        sd["solo"] = bool(s.get("solo"))
        sd["scene_mode"] = s.get("scene") if s.get("scene") in SCENE_MODES else None
        if s.get("note"):
            sd["note"] = s["note"]
        out[ctx] = sd
    return out


def assign_moments(catalog, intent, moments, params, rules=None):
    """Moments décrits en texte libre → playlists. Chaque moment va à la
    playlist dont les titres de départ lui conviennent le mieux ; un moment
    qu'aucune ne couvre en crée une, partie d'un de tes titres qui lui va
    (toujours un son, jamais une case). Modifie intent sur place."""
    from engine.vocab import SOUND_CONTEXTS
    tracks = catalog["tracks"]
    seeds = intent.setdefault("seeds", {})
    ctxs = list(intent["contexts"])

    def gfit(c, m):
        fs = [tracks[i]["f"] for i in seeds[c].get("ids") or [seeds[c]["id"]] if (tracks.get(i) or {}).get("f")]
        return sum(context_fit(f, m["context"], m.get("energy_shift", 0))[0] for f in fs) / len(fs) if fs else 0.0

    pairs = sorted(((gfit(c, m), c, i) for c in ctxs for i, m in enumerate(moments)), reverse=True)
    by_ctx, done = {}, set()
    for sc, c, i in pairs:
        if sc >= 0.55 and c not in by_ctx and i not in done:
            by_ctx[c] = moments[i]
            done.add(i)
    used = {i for sd in seeds.values() for i in (sd.get("ids") or [sd["id"]])}
    room = min(params["max_playlists"], len(SOUND_CONTEXTS))
    for i, m in enumerate(moments):
        if i in done:
            continue
        tid = _seed_for_moment(catalog, m, used, [tracks[x]["f"].get("family") for x in used if x in tracks], rules)
        if tid and len(ctxs) < room:
            c = SOUND_CONTEXTS[len(ctxs)]
            ctxs.append(c)
            lbl = short_title(tracks[tid]["name"])
            seeds[c] = {"kind": "track", "id": tid, "label": lbl, "ids": [tid], "labels": [lbl], "auto": True}
            used.add(tid)
        else:
            free = [c for c in ctxs if c not in by_ctx] or ctxs
            c = max(free, key=lambda c: gfit(c, m))
        by_ctx[c] = m
    intent["contexts"] = ctxs
    intent["moments"] = {c: {k: m.get(k) for k in ("label", "context", "energy_shift", "vocals", "calm")}
                         for c, m in by_ctx.items()}
    for c, m in by_ctx.items():
        if m.get("minutes"):
            intent.setdefault("durations", {})[c] = max(params["min_minutes"], min(300, int(m["minutes"])))


def _seed_for_moment(catalog, m, used, used_fams, rules=None):
    """Un de tes titres (aimé, avec extrait analysé) qui va bien à ce moment,
    et qui respecte tes règles (choisi par Musester, il ne les suspend pas)."""
    best, best_s = None, 0.6
    for t in catalog["tracks"].values():
        f = t.get("f")
        if not f or not t.get("liked") or t["id"] in used:
            continue
        fit = context_fit(f, m["context"], m.get("energy_shift", 0))[0]
        if fit < 0.6 or R.penalty(t, m["context"], rules):
            continue
        s = (fit + (0.3 if t.get("emb") else 0) + 0.3 * min(1.0, t.get("plays_14d", 0) / 4) + 0.3 * min(1.0, t.get("plays_decay", 0) / 3)
             - 0.4 * t.get("fatigue", 0) - (0.2 if f.get("family") in used_fams else 0))
        if s > best_s:
            best, best_s = t["id"], s
    return best


# Poids de la scène : écrasant quand tu pars d'un titre que tu as choisi
# librement, important mais plus ouvert pour les playlists du matin (on ne
# part que de 9 propositions : il faut accepter d'autres musiques)
SCENE_W = {"solo": 2.2, "group": 0.9}
# Un titre n'apparaît pas dans plus de 2 playlists d'une même journée
DAY_MAX_REPEAT = 2
# Proximité de scène minimale pour entrer dans une playlist depuis un titre
SCENE_CUT = {"strict": 0.5, "near": 0.3}
# Quand la scène ne suffit pas à tenir la durée : jusqu'où on élargit
SCENE_CUT_NEAR = {"strict": 0.3, "near": 0.18}
# Réglage d'une playlist depuis un titre : même scène / scènes voisines / ouvert
SCENE_MODES = {"strict": (3.2, 0.55, 0.7), "near": (2.2, 0.65, 0.85), "open": (0.9, 0.8, 1.0),
               # « Tous styles » (5.31) : le genre ne compte pas, ce que tu
               # demandes (calme, voix, message) prime ; le titre donne la couleur
               "any": (0.0, 9.0, 1.0)}


def duel_memory(catalog, sd):
    """Ce que tes duels ont appris pour ce titre de départ (5.22)."""
    seeds = set(sd.get("tracks") or []) | {sd.get("id")}
    tracks = catalog["tracks"]
    m = {"win": set(), "lose": set(), "win_art": {}, "lose_art": {}}
    for s, w, l in catalog.get("duels") or []:
        if s not in seeds:
            continue
        for tid, key in ((w, "win"), (l, "lose")):
            if tid and tid in tracks:
                m[key].add(tid)
                for a in tracks[tid].get("artist_ids") or []:
                    m[key + "_art"][a] = m[key + "_art"].get(a, 0) + 1
    return m if (m["win"] or m["lose"]) else None


def duel_term(t, m) -> float:
    arts = t.get("artist_ids") or []
    b = 0.6 if t["id"] in m["win"] else 0.0
    b -= 1.0 if t["id"] in m["lose"] else 0.0
    b += 0.2 * min(2, max([m["win_art"].get(a, 0) for a in arts] or [0]))
    b -= 0.35 * min(2, max([m["lose_art"].get(a, 0) for a in arts] or [0]))
    return b


def scene_term(x: float, w: float) -> float:
    """Bonus de scène : positif dans la scène, négatif autour, et franchement
    négatif tout à fait hors scène (un titre que tu adores ne suffit pas à
    rattraper un rap français au milieu de trap metal)."""
    return w * (x - 0.4) - (0.6 * w if x < 0.15 else 0)


def scene_weight(sd) -> float:
    if sd.get("scene_mode") in SCENE_MODES:
        return SCENE_MODES[sd["scene_mode"]][0]
    return SCENE_W["solo" if sd.get("solo") else "group"]


def scene_fits(catalog, sd, sfit, pool):
    """Proximité de scène de chaque titre avec les titres de départ, et les
    titres de la même scène qui entrent en lice même s'ils sonnent un peu
    autrement (un artiste voisin n'a pas toujours le même son)."""
    ids = [m["id"] for m in sd.get("members") or [sd] if m.get("kind") == "track"] or sd.get("tracks") or []
    sc = scene_of(catalog, ids)
    mode = sd.get("scene_mode") or ("near" if sd.get("solo") else "open")
    _, gate, off = SCENE_MODES[mode]
    for t in pool:
        x = sc.get(t["id"], 0)
        if x >= gate:
            sfit[t["id"]] = max(sfit.get(t["id"], 0), round(0.5 + 0.3 * x, 3))
        elif x < 0.2 and t["id"] in sfit and off < 1:
            sfit[t["id"]] = round(sfit[t["id"]] * off, 3)  # hors scène : recule
    return sc, sfit


# Humeurs qui se contredisent : un titre qui porte l'une, sans rien de
# l'autre côté, détonne à côté d'un titre de départ qui porte l'autre
MOOD_SIDES = [
    ({"introspective", "melancholic", "dark", "tense", "mysterious"}, {"playful", "festive"}),
    ({"peaceful", "dreamy", "romantic", "warm"}, {"aggressive", "tense"}),
    ({"melancholic", "introspective"}, {"euphoric", "triumphant"}),
]


def mood_clash(moods, seed_moods) -> float:
    """0 (rien ne détonne) à 1, entre les humeurs d'un titre et celles du titre de départ."""
    if not moods or not seed_moods:
        return 0.0
    m, worst = set(moods), 0.0
    for a, b in MOOD_SIDES:
        for mine, other in ((a, b), (b, a)):
            if seed_moods & mine and not seed_moods & other and m & other and not m & mine:
                # Une humeur neutre à côté (« groovy ») n'excuse rien
                worst = max(worst, 0.6 + 0.4 * len(m & other) / len(m))
    return round(worst, 3)


def measurable(note) -> bool:
    """La demande dit-elle quelque chose qui se mesure sur un titre ?"""
    return bool(note) and bool(note.get("energy_shift") or note.get("calm") or note.get("dance")
                               or note.get("vocals") == "instrumental" or note.get("energy_min")
                               or note.get("energy_max") or note.get("era_from") or note.get("languages"))


def neighbours(params, note) -> int:
    """Combien de voisins du titre de départ entrent en lice. Une demande qui
    prime sur le genre du titre, ou un genre précis, élargit le cercle :
    sinon elle n'a rien parmi quoi choisir."""
    keep = params.get("sound_neighbours", 120)
    if note and (note.get("genre_free") or note.get("prefer_families") or note.get("theme")):
        return int(keep * 2.5)
    # Énergie, voix, danse ou humeur demandées (5.34) : un cercle plus large,
    # sinon le réglage n'a presque rien parmi quoi choisir
    if note and (measurable(note) or note.get("vocals") == "fewer" or note.get("moods")
                 or note.get("vibe") not in (None, "auto")):
        return int(keep * 1.8)
    return keep


def note_ok(f: dict, note: dict, t: dict = None) -> bool:
    """Le titre répond-il à ce qui se mesure dans la demande (énergie, voix,
    danse, époque, langue) ? Le même jugement pour toute demande (5.36)."""
    e, se = f.get("energy") or 3, note.get("seed_energy") or 3
    shift = note.get("energy_shift") or 0
    if shift > 0 and e < (min(4, se + 1) if se <= 3 else 4):
        return False
    # Plus calme : un cran sous le titre, mais un titre déjà doux reste doux
    if (shift < 0 or note.get("calm")) and e > max(2, se - (1 if shift < 0 else 0)):
        return False
    if note.get("energy_max") and e > note["energy_max"]:
        return False
    if note.get("energy_min") and e < note["energy_min"]:
        return False
    if note.get("vocals") == "instrumental" and f.get("vocals") == "vocal":
        return False
    if note.get("vocals") == "vocal" and f.get("vocals") == "instrumental":
        return False
    if note.get("dance") and (f.get("danceability") or 3) < 3:
        return False
    if t is not None:
        y = _year(t)
        if note.get("era_from") and y and not (note["era_from"] - 2 <= y <= (note.get("era_to") or 2100) + 2) \
                and (note.get("ask_scores") or {}).get(t.get("id"), 0) < 2:
            # Sauf si l'IA l'a jugé de l'époque demandée (5.56) : un classique
            # de 1976 encore très écouté dans les années 90 y répond
            return False
        lg = _lang(t)
        if note.get("languages") and lg and f.get("vocals") != "instrumental" and lg not in note["languages"]:
            return False
    return True


def note_fits(sfit, pool, note, family=None) -> dict:
    """Ce qui répond à la demande entre en lice même loin du son du titre de
    départ (le titre donne la couleur, la demande le reste) : dans le genre du
    titre, ou partout si la demande prime sur le genre (« planant », « Noël »).
    Les titres trouvés pour un thème entrent toujours."""
    if not note:
        return sfit
    for tid in note.get("theme_ids") or []:
        sfit[tid] = max(sfit.get(tid, 0), 0.65)
    # Un thème (« musique bretonne de festival ») : ce qui entre de loin, c'est
    # ce que l'IA juge en plein dedans, pas tout ce qui est festif dans le
    # genre du titre de départ (5.37 : du rap allemand pour un fest-noz)
    if note.get("theme"):
        for tid, sc in (note.get("theme_scores") or {}).items():
            if sc >= 2:
                sfit[tid] = max(sfit.get(tid, 0), 0.6)
        return sfit
    if not measurable(note):
        return sfit
    # Style libre, mais dans les genres demandés s'il y en a (« planant, rock
    # alternatif et électro » ne veut pas dire n'importe quel titre calme)
    fams = list(note.get("prefer_families") or [])
    free = note.get("genre_free") and not fams
    fams = fams + ([family] if family else [])
    for t in pool:
        f = t.get("f") or {}
        if note_ok(f, note, t) and (free or any(theme_coherence(f, x) >= 0.6 for x in fams)):
            sfit[t["id"]] = max(sfit.get(t["id"], 0), 0.6 if free else 0.52)
    return sfit


def group_fits(pool, sd, ew, keep=120) -> dict:
    """Voisins en son de chacun des titres de départ d'une playlist."""
    out = {}
    for m in sd.get("members") or [sd]:
        for tid, f in sound_fits(pool, m["profile"], ew, keep).items():
            if f > out.get(tid, 0):
                out[tid] = f
    return out


def group_sounds(catalog, sounds, params) -> list:
    """Titres cochés le matin → groupes : deux titres partagent une
    playlist s'ils ont les mêmes voisins dans ta bibliothèque, ou s'ils sont
    de genres proches avec des sons assez voisins (5.16). Chaque titre doit
    aller avec tous ceux de son groupe. Depuis 5.46, seulement s'ils sont
    aussi de la même scène (proximité ≥ 0.5) : deux sons voisins de scènes
    différentes (Matmatah et OOMPH!) font deux playlists."""
    from engine.scene import build_index, track_sim
    tracks = catalog["tracks"]
    sidx = build_index(catalog)
    ew = (params.get("audio") or {}).get("emb_weight", 0.5)
    pool = [t for t in tracks.values() if t.get("f")]
    for t in pool:
        t.setdefault("_vec", sound_vec(t))
    neigh = {}
    for s in sounds:
        t = tracks.get(s["id"])
        if not t or not t.get("f"):
            continue
        fam = t["f"].get("family")
        fits = sound_fits(pool, sound_profile(t["f"], t["_vec"]), ew, params.get("sound_neighbours", 120))
        neigh[s["id"]] = {k for k in fits if theme_coherence(tracks[k]["f"], fam) >= 0.45}

    def score(a, b):
        if a not in neigh or b not in neigh:
            return 0.0
        # Énergies trop éloignées (une ballade et du métal) : deux playlists,
        # même si les genres se touchent (5.34)
        if abs((tracks[a]["f"].get("energy") or 3) - (tracks[b]["f"].get("energy") or 3)) > 1:
            return 0.0
        if (sidx["has_graph"] or sidx["has_scenes"]) and track_sim(sidx, tracks[a], tracks[b]) < 0.5:
            return 0.0
        na, nb = neigh[a], neigh[b]
        ov = len(na & nb) / max(1, min(len(na), len(nb)))
        fa, fb = tracks[a]["f"], tracks[b]["f"]
        fs = family_similarity(fa.get("family"), fb.get("family"))
        ss = sound_sim(tracks[a]["_vec"], tracks[b]["_vec"], ew)
        return max(ov / 0.25, (fs >= 0.5 and ss >= 0.4) * 1.0 * min(fs / 0.5, ss / 0.4))

    groups = []
    for s in sounds:
        # Choisi depuis un titre, ou séparé à la main le matin (5.52) :
        # toujours sa propre playlist
        if s.get("solo") or s.get("apart"):
            groups.append([s])
            continue
        best, best_v = None, 1.0
        for g in groups:
            if g[0].get("solo") or g[0].get("apart"):
                continue
            v = min(score(s["id"], m["id"]) for m in g)
            if v >= best_v:
                best, best_v = g, v
        if best is None:
            groups.append([s])
        else:
            best.append(s)
    return groups


_FEAT = re.compile(r"\s*[\(\[](?:feat|with|ft|from|remaster|live|version|radio|edit|mono|stereo)[^\)\]]*[\)\]]", re.I)


def short_title(name: str) -> str:
    """« Time - Remastered 2010 » → « Time »."""
    n = _FEAT.sub("", name or "")
    n = re.split(r"\s+-\s+", n)[0].strip()
    return n if len(n) <= 32 else n[:31].rstrip() + "…"


def _prepare_pool(catalog, intent, params, discovery) -> list:
    """Prétraitement indépendant du contexte (statut, catégorie, score de base…)."""
    pool = []
    for t in catalog["tracks"].values():
        if not t.get("f"):
            continue
        t["_prio"] = resolve_priority(t, catalog["priorities"])
        if t["_prio"][0] == "avoid":
            continue
        t["_wave_id"] = catalog["track_wave"].get(t["id"]) if t.get("liked") else None
        t["_cat"] = category(t, catalog, params)
        t["_comp"] = base_components(t, catalog, params, discovery)
        t["_base"] = base_score(t["_comp"], params, discovery)
        t["_pref"] = preference_score(t, intent)
        t["_vec"] = sound_vec(t)
        pool.append(t)
    return pool


def pick_replacement(catalog, intent, params, ctx, theme, current, excluded=(), day_used=None, seed=0, removed=()):
    """Meilleur titre pour remplacer un titre retiré d'une playlist, sans
    tout recomposer : mêmes filtres (contexte, règles, cohérence avec le
    thème, plafond par artiste) et même calcul que le remplissage, compte
    tenu de ce qui reste dans la playlist. → (id, explication) ou (None, None)."""
    rng = random.Random(seed)
    w = params["weights"]
    discovery = float(intent.get("discovery", 0.4))
    vibe = intent.get("vibe", "auto")
    rules = intent.get("rules") or []
    tracks = catalog["tracks"]
    pool = _prepare_pool(catalog, intent, params, discovery)
    sel = [tracks[t] for t in current if t in tracks and tracks[t].get("f")]
    for t in sel:
        t.setdefault("_vec", sound_vec(t))
    centroid = sound_mean([t["_vec"] for t in sel]) if sel else None
    ew = (params.get("audio") or {}).get("emb_weight", 0.5)
    art_n = {}
    for t in sel:
        for a in t.get("artist_ids") or []:
            art_n[a] = art_n.get(a, 0) + 1
    total_ms = sum(t.get("duration_ms") or 200000 for t in sel)
    art_cap = max(2, round(params["artist"]["per_hour"] * max(total_ms, 3.6e6) / 3.6e6))
    rule_cap = R.artist_cap(ctx, rules)
    if rule_cap:
        art_cap = min(art_cap, rule_cap)
    skip = set(current) | set(excluded)
    best = None
    # Pas une autre version d'un morceau déjà là (« Les nains de jardin » /
    # « Nains de jardins ») ; un thème vaut aussi pour les remplaçants (5.39)
    songs = _Songs()
    for t in sel:
        songs.add(t)
    ss = sound_seeds(catalog, intent, [ctx]).get(ctx) if is_sound(ctx) else None
    if ss and not ss.get("auto"):
        rules = R.waived_for([tracks[i] for i in ss["tracks"] if i in tracks], rules)
    note = plan_note(intent, ctx) if is_sound(ctx) else None
    # Ce que tu viens de retirer de cette playlist : ses sosies et ses
    # artistes reculent aussi (trois rap FR retirés → pas un quatrième)
    gone = [tracks[x] for x in removed if x in tracks and tracks[x].get("f")]
    for x in gone:
        x.setdefault("_vec", sound_vec(x))
    gone_art = {}
    for x in gone:
        for a in x.get("artist_ids") or []:
            gone_art[a] = gone_art.get(a, 0) + 1
    sfit = note_fits(group_fits(pool, ss, ew, neighbours(params, note)), pool, note, ss.get("family")) if ss else None
    scene = {}
    if sfit is not None:
        scene, sfit = scene_fits(catalog, ss, sfit, pool)
    scene_w = scene_weight(ss or {})
    duels = duel_memory(catalog, ss) if ss else None
    th = (note or {}).get("theme_scores") if (note or {}).get("theme") else None
    th_min = 2 if th and sum(1 for t in pool if th.get(t["id"], 0) >= 2 and t["id"] not in skip) else 1
    ask = (note or {}).get("ask_scores") or {}
    ask_min = 2 if sum(1 for t in pool if ask.get(t["id"], 0) >= 2 and t["id"] not in skip) >= 3 else 1
    cands = []
    for t in pool:
        if t["id"] in skip or songs.has(t):
            continue
        if th is not None and th.get(t["id"], 0) < th_min:
            continue
        if ((note or {}).get("ask_scores") or {}).get(t["id"], 1) < ask_min:
            continue  # contredit ta demande (5.49), ou neutre quand mieux existe (5.51)
        if note and note.get("vocals") in ("vocal", "instrumental") and t.get("f") and \
                t["f"].get("vocals") == ("instrumental" if note["vocals"] == "vocal" else "vocal"):
            continue
        if sfit is not None:
            fit = sfit.get(t["id"], 0)
        else:
            fit, _ = context_fit(t["f"], ctx, intent.get("energy_shift", 0))
        if fit < params["fit_threshold"]:
            continue
        coh = max(theme_coherence(t["f"], th) for th in ([theme] + ((ss or {}).get("families") or [])
                                                          + note_families(note)))
        if scene:
            coh = max(coh, scene.get(t["id"], 0))
        if coh < params.get("coherence_relaxed", params["coherence_floor"]):
            continue
        arts = t.get("artist_ids") or []
        a_n = max([art_n.get(a, 0) for a in arts] or [0])
        if a_n >= art_cap:
            continue
        sim = sound_sim(t["_vec"], centroid, ew) if centroid else 0.7
        sw = params.get("sound_weight", 0.55)
        u = (_ctx_utility(t, fit, w, vibe, ctx, rules) + rng.gauss(0, w["noise"] / 2)
             - w.get("length", 0.5) * length_penalty(t, ctx, params)
             + w["coherence"] * ((1 - sw) * coh + sw * sim)
             - params["artist"]["soft_penalty"] * a_n)
        if scene:
            u += scene_term(scene.get(t["id"], 0), scene_w)
        if duels:
            u += duel_term(t, duels)
        u += _note_bonus(t, note)  # le message de la playlist vaut aussi pour ses remplaçants
        if gone:
            near = max(sound_sim(t["_vec"], x["_vec"], ew) for x in gone)
            u -= 2.0 * max(0.0, near - 0.55) + 0.8 * max([gone_art.get(a, 0) for a in arts] or [0])
        if day_used and t["id"] in day_used:
            if day_used[t["id"]] >= DAY_MAX_REPEAT:
                continue
            u -= params["duplicate_penalty"] * day_used[t["id"]]
        cands.append((u, t, fit, coh, scene.get(t["id"], 0) if scene else 1.0))
    # La scène tenue comme à la création (5.43) : un remplaçant vient de la
    # scène, puis de la scène voisine, et de plus loin seulement s'il ne
    # reste rien (avant, « Refaire » sur un titre de Stupeflip allait chercher
    # du nu metal que la création n'aurait jamais pris)
    mode = (ss or {}).get("scene_mode") or ("near" if (ss or {}).get("solo") else "open")
    # « Sa scène » / « et ses voisines » : jamais hors scène ; plutôt pas de
    # remplaçant qu'un intrus
    tiers = [SCENE_CUT[mode], SCENE_CUT_NEAR[mode]] if scene and mode in SCENE_CUT else [-1]
    best = None
    for cut in tiers:
        ok = [c for c in cands if c[4] >= cut]
        if ok:
            best = max(ok, key=lambda c: c[0])
            break
    if not best:
        return None, None
    u, t, fit, coh, _ = best
    return t["id"], {"cat": t["_cat"], "fit": round(fit, 2), "coh": round(coh, 2), "util": round(u, 2),
                     "prio": t["_prio"][0], "parts": {k: round(v, 2) for k, v in t["_comp"].items()},
                     "why": why(t), "reason": "remplaçant"}


def _ctx_utility(t, fit, w, vibe, ctx=None, rules=None):
    u = t["_base"] + w["fit"] * fit + w["vibe"] * vibe_score(t["f"], vibe) + w["universe"] * t["_pref"]
    if rules:
        u += R.bonus(t, ctx, rules) - R.penalty(t, ctx, rules)
    return u


def _choose_theme(ctx, ctx_fits, tracks, intent, params, rng, vibe, used_themes):
    """Famille-cœur de la playlist : celle qui rassemble le plus de « masse »
    parmi les morceaux compatibles — masse pondérée par l'écoute récente
    (vagues de likes, écoutes, priorités), pas par le simple nombre de titres.
    Une famille déjà prise par une autre playlist du jour est pénalisée."""
    w = params["weights"]
    floor = params["coherence_floor"]
    min_ms = params["min_minutes"] * 60000
    items = []
    fams = set()
    for tid, fit in ctx_fits.items():
        t = tracks[tid]
        c = t["_comp"]
        u = max(0.0, _ctx_utility(t, fit, w, vibe, ctx, intent.get("rules"))) + 0.9 * c["wave"] + 0.5 * c["affinity"] + 0.3 * c["priority"]
        items.append((t, u))
        if t["f"].get("family") and t["f"]["family"] != "other":
            fams.add(t["f"]["family"])
    musts = [t for t, _ in items if t["_prio"][0] == "must"
             and ctx_fits.get(t["id"], 0) >= params["must_fit_threshold"]]
    prefer_u = intent.get("universes") or []
    avoid_u = intent.get("avoid_universes") or []
    masses = {}
    for fam in sorted(fams):  # ordre stable : même graine = même thème
        scored = []
        avail = 0
        for t, u in items:
            coh = theme_coherence(t["f"], fam)
            if coh < floor:
                continue
            scored.append(u * coh)
            avail += t["duration_ms"] or 200000
        scored.sort(reverse=True)
        mass = sum(scored[:40])
        if avail < min_ms:
            mass *= 0.5
        uni = FAMILIES.get(fam, "songs")
        if uni in prefer_u:
            mass *= 1.5
        if uni in avoid_u or fam in (intent.get("avoid_families") or []):
            mass = 0
        if fam in (intent.get("prefer_families") or []) or fam in R.preferred_families(ctx, intent.get("rules")):
            mass *= 1.5
        # Les indispensables compatibles avec ce contexte attirent le thème
        if any(theme_coherence(m["f"], fam) >= 0.5 for m in musts):
            mass *= 1.35
        for g in used_themes:
            sim = family_similarity(fam, g)
            if sim >= 1:
                mass *= 0.3
            elif sim >= 0.6:
                mass *= 0.65
        masses[fam] = mass * rng.uniform(0.9, 1.1)
    theme = max(masses, key=masses.get) if masses and any(masses.values()) else "pop"
    top = dict(sorted(masses.items(), key=lambda x: -x[1])[:6])
    return {"theme": theme, "masses": {k: round(v, 2) for k, v in top.items()}, "pre": []}


def _far_universe(f: dict, theme: str) -> bool:
    """Univers éloigné du thème (ex. cinématique dans une playlist pop) : un
    indispensable n'y est jamais placé, un joker non plus."""
    return universe_affinity(universe_of(f), FAMILIES.get(theme, "songs")) <= 0.3


def _place_musts(catalog, pool, plans, fits, params):
    """Garantie conditionnelle des incontournables : placé dans au moins une
    playlist compatible (fit ≥ seuil renforcé ET cohérent avec son thème),
    jamais dans une playlist incompatible, jamais de playlist créée pour lui."""
    report = {"_unplaced": []}
    units = [(scope, iid) for (scope, iid), s in catalog["priorities"].items() if s == "must"]
    by_id = {t["id"]: t for t in pool}
    cap = {ctx: max(2, int(params["durations"].get(ctx, 60) / 3.6 * 0.3)) for ctx in plans}
    for scope, iid in units:
        if scope == "track":
            cands = [by_id[iid]] if iid in by_id else []
        elif scope == "album":
            cands = [t for t in pool if t.get("album_id") == iid]
        else:
            cands = [t for t in pool if iid in (t.get("artist_ids") or [])]
        cands = [t for t in cands if t["_prio"][0] != "avoid"]
        best = None
        for ctx, plan in plans.items():
            if len(plan["pre"]) >= cap[ctx]:
                continue
            for t in cands:
                fit = fits[ctx].get(t["id"])
                # De la scène du titre de départ (5.58) : le seuil ordinaire
                # suffit (« Time », de la scène de « Darkest Night », restait
                # à 0.56 en son et n'était jamais placé)
                in_scene = (plan.get("scene") or {}).get(t["id"], 0) >= SCENE_CUT["near"]
                need = params["fit_threshold"] if in_scene else params["must_fit_threshold"]
                if fit is None or fit < need:
                    continue
                if t["id"] in plan["pre"]:
                    continue
                coh = theme_coherence(t["f"], plan["theme"])
                if coh < 0.5 or _far_universe(t["f"], plan["theme"]):
                    continue
                score = fit * coh + 0.05 * t["_base"]
                if best is None or score > best[0]:
                    best = (score, ctx, t["id"])
        label = (catalog.get("labels") or {}).get((scope, iid), iid)
        if best:
            plans[best[1]]["pre"].append(best[2])
            report.setdefault(best[1], []).append({"scope": scope, "id": iid, "label": label, "track": best[2]})
        else:
            report["_unplaced"].append({"scope": scope, "id": iid, "label": label,
                                        "reason": "aucune playlist du jour compatible"})
    return report


def _exploring(t: dict) -> bool:
    """Titre pas encore connu d'un artiste / album « à explorer »."""
    return (t.get("_prio") or ("normal",))[0] == "deepen" and not t.get("liked") and not t.get("heard")


def _fill(ctx, plan, ctx_fits, tracks, intent, params, rng, discovery, vibe, day_used, day_artists,
          fam_n=None, explore_n=None):
    w = params["weights"]
    rules = plan["rules"] if "rules" in plan else (intent.get("rules") or [])
    theme = plan["theme"]
    target_ms = max(params["min_minutes"], intent.get("durations", {}).get(ctx) or params["durations"].get(ctx, 60)) * 60000
    min_ms = params["min_minutes"] * 60000
    targets = category_targets(discovery, params["novelty_factor"].get(ctx, 0.8))
    art_cap = max(2, round(params["artist"]["per_hour"] * target_ms / 3600000))
    rule_cap = R.artist_cap(ctx, rules)
    if rule_cap:
        art_cap = min(art_cap, rule_cap)
    familiarity = 1 - discovery

    # Cohérence d'abord : on remplit avec le thème strict (titres likés ET
    # découvertes cohérentes), et on n'assouplit le plancher qu'ensuite, pour
    # compléter si la playlist reste trop courte.
    themes = plan.get("themes") or [theme]
    cohs = {tid: max(theme_coherence(tracks[tid]["f"], th) for th in themes) for tid in ctx_fits}
    scene = plan.get("scene") or {}
    if scene:
        # Même scène = cohérent, même si l'IA a rangé l'artiste dans une
        # autre famille
        cohs = {tid: max(c, scene.get(tid, 0)) for tid, c in cohs.items()}
    floor = params["coherence_floor"]
    any_style = (plan.get("seed") or {}).get("scene_mode") == "any"
    if any_style or ((plan.get("note") or {}).get("genre_free") and not (plan.get("note") or {}).get("prefer_families")):
        # Tous styles, ou une demande qui prime sur le genre (« planant »,
        # « Noël ») : pas de plancher de genre ; la cohésion se fait au son
        # Tous styles : pas de plancher de genre ; la cohésion se fait au son
        cohs = {tid: max(c, floor) for tid, c in cohs.items()}
    relaxed_floor = min(floor, params.get("coherence_relaxed", floor))
    cands, strict = {}, set()
    sd = plan.get("seed")
    ew = (params.get("audio") or {}).get("emb_weight", 0.5)
    # « Refaire » (5.25) : les titres de la version précédente reculent, et
    # quand peu de titres collent (scène pointue, sans paroles…), le tirage
    # est plus libre : sinon on retombait sur 95 % des mêmes titres
    prev = plan.get("previous") or set()
    need = target_ms / 215000
    noise = w["noise"] * (1.6 if len(ctx_fits) < 2.5 * need else 1.0)
    # Ce que tu as demandé explicitement est tenu (5.34) : « sans paroles »
    # écarte les titres chantés, « peu connus » les stars, « connus » les
    # inconnus. Mieux vaut une playlist plus courte (on le dit) que des titres
    # qui contredisent la demande ; on n'assouplit que s'il ne reste presque rien
    note = plan.get("note") or {}
    seed_ids = set((sd or {}).get("tracks") or [])
    hard = []
    if note.get("vocals") == "instrumental":
        hard.append(("vocals", lambda t: t["f"].get("vocals") == "vocal"))
    elif note.get("vocals") == "vocal":
        # « Chanté » tenu comme « sans paroles » (5.41) : un bagad
        # instrumental n'entre pas dans une playlist que tu veux chantée
        hard.append(("vocals", lambda t: t["f"].get("vocals") == "instrumental"))
    if measurable({**note, "vocals": None}):
        hard.append(("mood", lambda t: not note_ok(t["f"], {**note, "vocals": None}, t)))
    if note.get("theme_scores"):
        # Hors sujet ou pas encore jugé par l'IA ; puis, s'il y a assez de
        # titres en plein dans le thème, les « neutres » aussi (5.37)
        hard.append(("theme", lambda t: note["theme_scores"].get(t["id"], 0) == 0))
        hard.append(("theme_strong", lambda t: note["theme_scores"].get(t["id"], 0) < 2))
    if note.get("ask_scores"):
        # Ta demande écrite, jugée par l'IA (5.49) : ce qui la contredit
        # n'entre pas (un titre pas encore jugé passe)
        hard.append(("ask", lambda t: note["ask_scores"].get(t["id"], 1) == 0))
        # S'il y a de quoi faire la durée avec des titres qui y répondent
        # vraiment, les « neutres » sortent aussi (5.50, comme un thème) :
        # « pour coder concentré » ne garde pas une ouverture épique
        # Un titre pas encore jugé passe tant que la vérification tourne
        # (5.58) : sinon seuls les premiers retenus étaient jamais notés, et
        # un candidat juste derrière (« The Line ») ne pouvait plus entrer
        dflt = 2 if note.get("ask_open") else 1
        hard.append(("ask_strong", lambda t: note["ask_scores"].get(t["id"], dflt) < 2))
    if note.get("popularity") == "underground":
        hard.append(("fame", lambda t: (t.get("fame") or 0) >= 78))
    elif note.get("popularity") == "known":
        hard.append(("fame", lambda t: t.get("fame") is not None and t["fame"] < 35))
        # « Cultes », « connus » : la chanson elle-même (5.55). La popularité
        # Spotify du titre tranche là où l'IA ne connaît pas la scène (un
        # titre d'album d'Armens n'est pas un classique breton)
        hard.append(("hits", lambda t: t.get("pop") is not None and t["pop"] < 25))
    # Humeur du titre de départ (5.50) : sans demande d'humeur, un rap
    # introspectif ne se mêle pas de rap potache ni un titre paisible de
    # titres agressifs. Une humeur demandée l'emporte
    seed_moods = set() if note.get("moods") or measurable(note) else \
        {m for x in seed_ids if x in tracks for m in (tracks[x].get("f") or {}).get("moods") or []}
    dropped, kept_hard = {}, []
    # Tenu seulement s'il reste de quoi faire l'essentiel de la durée (5.35 :
    # avec 8 titres suffisants, 90 min « plus calmes » donnaient 39 min)
    floor_n = min(params.get("min_tracks_floor", 15), max(5, round(need * 0.85)))
    for key, bad in hard:
        out = {tid for tid in ctx_fits if tid not in seed_ids and bad(tracks[tid])}
        # Le thème (« musique bretonne ») tient toujours (5.38) : une playlist
        # plus courte plutôt qu'à moitié hors sujet
        if len(ctx_fits) - len(out) >= max(floor_n, need * 0.8) or \
                (key in ("theme", "ask", "hits") and len(ctx_fits) - len(out) >= 5):
            kept_hard.append(key)
            ctx_fits = {tid: f for tid, f in ctx_fits.items() if tid not in out}
        else:
            dropped[key] = len(ctx_fits) - len(out)
    for tid, fit in ctx_fits.items():
        t = tracks[tid]
        coh = cohs[tid]
        if coh < relaxed_floor:
            continue
        if coh >= floor:
            strict.add(tid)
        static = (_ctx_utility(t, fit, w, vibe, ctx, rules) + rng.gauss(0, noise)
                  + (_note_bonus(t, plan.get("note")) if any_style else 0)
                  - (w.get("redo", 2.0) if tid in prev else 0)
                  - w.get("length", 0.5) * length_penalty(t, ctx, params)
                  - (R.EXCLUDE_WEIGHT if tid in plan.get("soft", ()) else 0)
                  + _note_bonus(t, plan.get("note")))
        if sd and not t.get("emb") and any(tracks[x].get("emb") for x in seed_ids if x in tracks):
            # Son deviné (pas encore écouté par l'analyse audio) : un peu
            # moins sûr qu'un titre dont on connaît vraiment le son (5.36)
            static -= 0.25
        if scene:
            static += scene_term(scene.get(tid, 0), plan.get("scene_w", 1.0))
        if seed_moods and tid not in seed_ids:
            static -= w.get("mood_clash", 1.4) * mood_clash(t["f"].get("moods") or [], seed_moods)
        if plan.get("duels"):
            static += duel_term(t, plan["duels"])
        if sd and not (note.get("energy_shift") or note.get("calm") or note.get("dance")):
            # « Comme le titre » (5.35) : l'énergie reste près de celle du
            # titre de départ (un titre doux donnait une playlist à 3,3)
            se0 = (intent.get("_seed_energy") or {}).get(ctx)
            if se0:
                static -= 0.6 * max(0.0, abs((t["f"].get("energy") or 3) - se0) - 0.5)
        if sd:
            # Classés par ressemblance avec le titre (ou l'artiste) de départ
            static += w.get("seed", 1.4) * (0.5 if any_style else 1.0) * \
                max(sound_sim(t["_vec"], m["vec"], ew) for m in sd.get("members") or [sd])
            if any(m["artist"] and m["artist"] in (t.get("artist_ids") or []) for m in sd.get("members") or [sd]):
                static += 0.3
        cands[tid] = (static, fit, coh)

    selected, explain = [], {}
    songs = _Songs()
    art_n, wave_n, cat_n = {}, {}, {c: 0 for c in CATEGORIES}
    sub_n, lang_n = {}, {}
    years = []
    sound_w = params.get("sound_weight", 0.55)
    dur = 0
    centroid = None
    sel_vecs = []

    def add(tid, util, reason=None, joker=False):
        nonlocal dur, centroid
        t = tracks[tid]
        selected.append(tid)
        songs.add(t)
        dur += t["duration_ms"] or 200000
        for a in t.get("artist_ids") or []:
            art_n[a] = art_n.get(a, 0) + 1
        wid = (t.get("_wave_id"))
        if wid:
            wave_n[wid] = wave_n.get(wid, 0) + 1
        cat_n[t["_cat"]] += 1
        if explore_n is not None and _exploring(t):
            explore_n[0] += 1
        sg = _subgenre(t["f"])
        if sg:
            sub_n[sg] = sub_n.get(sg, 0) + 1
        lg = _lang(t)
        if lg:
            lang_n[lg] = lang_n.get(lg, 0) + 1
        if _year(t):
            years.append(_year(t))
        sel_vecs.append(t["_vec"])
        centroid = sound_mean(sel_vecs)
        static, fit, coh = cands.get(tid, (0, ctx_fits.get(tid, 0), theme_coherence(t["f"], theme)))
        explain[tid] = {
            "cat": t["_cat"], "fit": round(fit, 2), "coh": round(coh, 2),
            "util": round(util, 2), "prio": t["_prio"][0],
            "parts": {k: round(v, 2) for k, v in t["_comp"].items()},
            "why": (["Ton point de départ"] if reason == "titre de départ" else [])
                   + why(t, must=reason == "incontournable", joker=joker),
            **({"reason": reason} if reason else {}),
            **({"joker": True} if joker else {}),
        }

    for tid in plan["pre"]:
        if tid in cands or tid in ctx_fits:
            is_seed = bool(sd) and sd["kind"] == "track" and tid in {m["id"] for m in sd.get("members") or [sd]}
            add(tid, cands.get(tid, (0,))[0], reason="titre de départ" if is_seed else "incontournable")

    # Place réservée aux jokers (titres aimés hors des cases)
    n_jokers = 0
    if params.get("wildcards_per_hour", 0) > 0:
        n_jokers = max(1, round(params["wildcards_per_hour"] * target_ms / 3600000))
    reserve = n_jokers * 210000

    capped = set()
    # Part d'inconnu (5.29) : une vraie limite, pas un coup de pouce. Avec
    # « surtout les tiens », des découvertes très bien notées (même scène,
    # artistes que tu écoutes) passaient devant tes likes. Dépassée seulement
    # pour atteindre la durée quand tes titres ne suffisent pas.
    unknown_cap = targets["deep_cut"] + targets["new_artist"] + 0.08
    # Petites bibliothèques, demandes de niche (5.36) : la part de tes titres
    # suit ceux qui collent vraiment (bon son, dans le style), pas un quota.
    # S'il y en a peu, les découvertes complètent au lieu de titres moyens
    if discovery > 0.15 and sd:
        good = sum((1.0 if tracks[x].get("emb") else 0.5) for x in strict
                   if (tracks[x].get("liked") or tracks[x].get("heard")) and ctx_fits.get(x, 0) >= 0.62)
        known_t = 1 - targets["deep_cut"] - targets["new_artist"]
        can = good / max(1.0, need)
        if can < known_t:
            gap = known_t - max(0.0, can)
            for k in ("familiar", "wave", "rediscovery"):
                if k in targets and known_t > 0:
                    targets[k] = max(0.0, targets[k] * (1 - gap / known_t))
            targets["new_artist"] += 0.7 * gap
            targets["deep_cut"] += 0.3 * gap
            unknown_cap += gap
    # « Surtout les tiens » : limite plus stricte. Mais la durée passe avant
    # la part de découvertes (5.47, ordre voulu : demande > scène > durée >
    # découvertes) : faute de tes titres, des inconnus de la même scène
    # complètent, au lieu d'une playlist raccourcie
    comfort = discovery <= 0.15
    if comfort:
        unknown_cap = targets["deep_cut"] + targets["new_artist"] + 0.02
    explore_cap = params.get("deepen_per_day", 3)
    if plan.get("scene") and (sd or {}).get("solo"):
        explore_cap = 99  # depuis un titre : découvrir la scène est le but

    # Scène tenue (« sa scène », « et ses voisines ») : pour finir la durée,
    # on assouplit le style, jamais jusqu'à un titre tout à fait hors scène
    # (5.53 : de la pop chantée au bout d'une playlist de musique de film).
    # Seul le plancher de titres le permet encore
    hold_scene = bool(scene) and (sd or {}).get("scene_mode") in ("strict", "near")

    def fill_until(limit, relaxed=False, uncapped=False, flooring=False):
        # La durée demandée est l'objectif (5.34) : plus de nombre minimal de
        # titres qui allongeait une playlist d'une heure à 1 h 20
        while dur < limit:
            best, best_u = None, -1e9
            n = len(selected)
            n_lang = sum(lang_n.values())
            dom_lang = max(lang_n, key=lang_n.get) if lang_n else None
            if not dom_lang or n_lang < 4 or lang_n[dom_lang] / n_lang < 0.6:
                dom_lang = None
            # Époque (5.24) : un titre à plus de 8 ans de l'époque médiane de la
            # playlist recule un peu (le rock de 2003 et celui de 2023 ne
            # s'écoutent pas toujours ensemble)
            era = sorted(years)[len(years) // 2] if len(years) >= 4 else None
            for tid, (static, fit, coh) in cands.items():
                if tid in explain or (not relaxed and tid not in strict):
                    continue
                if relaxed and hold_scene and not flooring and tid not in strict and scene.get(tid, 0) < 0.15:
                    continue
                # Jamais deux fois le même titre dans les playlists du jour,
                # sauf pour compléter une playlist trop courte
                if tid in day_used and (not relaxed or day_used[tid] >= DAY_MAX_REPEAT):
                    continue
                t = tracks[tid]
                # Une seule version d'un même morceau (live, orchestre, reprise…)
                if songs.has(t):
                    continue
                arts = t.get("artist_ids") or []
                a_n = max([art_n.get(a, 0) for a in arts] or [0])
                if a_n >= art_cap:
                    capped.add(tid)
                    continue
                if explore_n is not None and explore_n[0] >= explore_cap and _exploring(t):
                    continue
                if not uncapped and (comfort or (not relaxed and n >= 3)) and t["_cat"] in ("deep_cut", "new_artist") and \
                        (cat_n["deep_cut"] + cat_n["new_artist"] + 1) / (n + 1) > unknown_cap:
                    continue
                u = static
                if centroid:
                    # Cohésion : proche de l'ensemble ET de ses plus proches
                    # voisins dans la playlist (sinon un titre « moyen » de
                    # tout passe partout et la playlist s'éparpille)
                    near = sorted((sound_sim(t["_vec"], v, ew) for v in sel_vecs[-12:]), reverse=True)[:3]
                    lw = params.get("cohesion_local", 0.5)
                    sim = (1 - lw) * sound_sim(t["_vec"], centroid, ew) + lw * sum(near) / len(near)
                else:
                    sim = 0.7
                u += w["coherence"] * ((1 - sound_w) * coh + sound_w * sim)
                sg = _subgenre(t["f"])
                if n and sg:
                    u += w.get("subgenre", 0.35) * sub_n.get(sg, 0) / n
                if dom_lang and _lang(t) == dom_lang:
                    u += w.get("language", 0.25)
                if era and _year(t):
                    u -= w.get("era", 0.3) * min(2.0, max(0, abs(_year(t) - era) - 8) / 10)
                # Recul progressif (5.25) : le 2e titre d'un artiste passe
                # facilement, le 4e ou le 5e bien moins (même favori)
                u -= params["artist"]["soft_penalty"] * a_n * (1 + 0.5 * a_n)
                u -= params["artist"]["day_penalty"] * max([day_artists.get(a, 0) for a in arts] or [0])
                if tid in day_used:
                    u -= params["duplicate_penalty"] * (0.35 + 0.65 * (1 - familiarity)) * day_used[tid]
                wid = t.get("_wave_id")
                if wid and wave_n.get(wid, 0) >= params["wave_soft_cap"]:
                    u -= 0.3 * (wave_n[wid] - params["wave_soft_cap"] + 1)
                qk = QUOTA_OF.get(t["_cat"], t["_cat"])
                share = (cat_n[qk] + (cat_n["heard"] if qk == "familiar" else 0)) / n if n else 0
                u += w["quota"] * max(-0.5, min(0.5, targets[qk] - share))
                if u > best_u:
                    best, best_u = tid, u
            if best is None:
                return
            add(best, best_u)

    fill_until(target_ms - reserve)
    if n_jokers:
        _jokers(n_jokers, ctx_fits, cands, tracks, explain, centroid, day_used, art_n, art_cap,
                params, rng, fam_n or {}, add, theme, ctx, songs)
    fill_until(target_ms)
    capped_ms = dur
    # Tes titres ne suffisent pas : des découvertes du même style d'abord
    # (la cohérence tient), puis seulement on assouplit le style
    if dur < target_ms:
        fill_until(target_ms, uncapped=True)
    n_strict = len(selected)
    if dur < target_ms:
        fill_until(target_ms, relaxed=True, uncapped=True)
    # Plancher (5.17) : plus courte si peu de titres collent, mais jamais une
    # playlist de 2 titres. On élargit alors à tout ce qui convient au moment,
    # même hors du style, en prenant les plus proches du son. Proportionnel à
    # la durée demandée (5.34) : 45 min n'en exigent pas 15
    if len(selected) < floor_n:
        for tid, fit in ctx_fits.items():
            if tid not in cands:
                t = tracks[tid]
                cands[tid] = (_ctx_utility(t, fit, w, vibe, ctx, rules) - 0.5, fit, cohs.get(tid, 0))
        while len(selected) < floor_n:
            n0 = len(selected)
            fill_until(dur + 1, relaxed=True, uncapped=True, flooring=True)
            if len(selected) == n0:
                break

    # Diagnostic : d'où vient un éventuel manque
    diag = {"fit_ok": len(ctx_fits), "coherent": len(strict), "relaxed_pool": len(cands) - len(strict),
            "relaxed_used": len(selected) - n_strict, "artist_capped": len(capped - set(selected)),
            "liked_ok": sum(1 for t in strict if tracks[t].get("liked")),
            "disc_ok": sum(1 for t in strict if not tracks[t].get("liked"))}
    warnings = []
    # Ce que « mood » a tenu (5.55) : énergie, danse, ou seulement époque / langue
    if (note.get("energy_shift") or 0) > 0 or note.get("energy_min"):
        mood_w = "plus intenses"
    elif note.get("dance"):
        mood_w = "dansants"
    elif (note.get("energy_shift") or 0) < 0 or note.get("calm") or note.get("energy_max"):
        mood_w = "plus calmes"
    else:
        mood_w = " et ".join(x for x in ("de l'époque demandée" if note.get("era_from") else "",
                                         "dans la langue demandée" if note.get("languages") else "") if x) \
            or "qui répondent à ta demande"
    got_min, want_min = round(dur / 60000), round(target_ms / 60000)
    if comfort and dur > capped_ms + 60000 and capped_ms < target_ms:
        warnings.append("Pas assez de tes titres dans ce style : quelques découvertes complètent la durée.")
    for txt in plan.get("waived") or []:
        warnings.append(f"Règle « {txt} » suspendue ici : ton titre de départ la contredit.")
    if dropped.get("vocals") is not None and note.get("vocals") == "vocal":
        inst = sum(1 for t in selected if tracks[t]["f"].get("vocals") == "instrumental")
        warnings.append(f"Pas assez de titres chantés autour de celui-ci : {inst} instrumentaux sur {len(selected)}.")
    elif dropped.get("vocals") is not None:
        sung = sum(1 for t in selected if tracks[t]["f"].get("vocals") == "vocal")
        warnings.append(f"Pas assez de titres sans paroles autour de celui-ci : {sung} titres chantés sur "
                        f"{len(selected)}. « Tous styles » ou « Le son d'abord » en trouvent davantage.")
    if "mood" in dropped:
        warnings.append(f"Peu de titres {mood_w} autour de celui-ci : d'autres complètent la playlist.")
    if "fame" in dropped:
        warnings.append("Pas assez de titres à la notoriété demandée autour de celui-ci : "
                        "certains n'y répondent pas tout à fait.")
    smode = (sd or {}).get("scene_mode")
    asked = {"vocals": "chantés" if note.get("vocals") == "vocal" else "sans paroles", "mood": mood_w,
             "fame": "à la notoriété demandée",
             "theme": f"qui collent à « {note.get('theme')} »", "theme_strong": f"en plein dans « {note.get('theme')} »",
             "ask": "qui répondent à ta demande", "ask_strong": "qui répondent vraiment à ta demande",
             "hits": "vraiment connus"}
    said = [k for k in kept_hard if not (k == "theme" and "theme_strong" in kept_hard)
            and not (k == "ask" and "ask_strong" in kept_hard) and not (k == "fame" and "hits" in kept_hard)]
    if dur < target_ms * 0.9 and kept_hard:
        warnings.append(f"{got_min} min sur les {want_min} demandées : il n'y a pas plus de titres "
                        f"{' et '.join(asked[k] for k in said)} ici. Plus courte plutôt que de mettre des "
                        "titres qui ne répondent pas à ta demande.")
    elif dur < target_ms * 0.9 and comfort and any(tracks[t]["_cat"] in ("deep_cut", "new_artist") for t in cands):
        warnings.append(f"{got_min} min sur les {want_min} demandées : pas assez de tes titres ici, et tu as "
                        "choisi « Mes titres ». « Quelques découvertes » la complète.")
    elif dur < target_ms * 0.9 and plan.get("scene") and (sd or {}).get("solo"):
        warnings.append(f"{got_min} min sur les {want_min} demandées ({len(selected)} titres) : c'est tout ce que "
                        "j'ai qui répond à ta demande dans cette scène, même en allant chercher ses artistes proches. "
                        "L'exploration de cette nuit part de ce titre pour en trouver d'autres.")
    elif dur < target_ms * 0.9:
        warnings.append(f"{got_min} min sur les {want_min} demandées ({len(selected)} titres) : {diag['fit_ok']} titres "
                        f"{'ressemblent à ton titre de départ' if is_sound(ctx) else 'conviennent à ce moment'}, "
                        f"dont {diag['coherent']} dans le style de la playlist "
                        f"— plus courte plutôt que forcée.")
    if prev and len(selected) >= 8:
        again = sum(1 for t in selected if t in prev)
        if again / len(selected) > 0.6:
            tip = ("Élargir la scène ou passer à plus de découvertes en apportera d'autres."
                   if smode in ("strict", "near") or (sd and not smode) else
                   "Passer à « Moitié découvertes » ou plus en apportera d'autres." if discovery < 0.6 else
                   "L'exploration de cette nuit part de ce titre pour en trouver d'autres.")
            warnings.append(f"{again} titres sur {len(selected)} reviennent : il y a peu d'autres titres qui "
                            f"répondent à ta demande ici. {tip}")
    # Courbe d'énergie (5.34) : une soirée dansante monte puis redescend, une
    # demande douce s'apaise au lieu de finir fort
    flow = None
    if note.get("dance") or "festive" in (note.get("moods") or []):
        flow = "arc"
    elif note.get("calm") or (note.get("energy_shift") or 0) < 0 or (note.get("energy_max") or 5) <= 2:
        flow = "descending"
    ordered = _order(ctx, selected, tracks, rng, ew, first=sd["id"] if sd and sd["kind"] == "track" else None, flow=flow)
    mix = {c: 0 for c in CATEGORIES}
    for tid in ordered:
        mix[tracks[tid]["_cat"]] += 1
    return {"context": ctx, "theme": theme, "tracks": ordered, "explain": explain,
            "families": family_mix(ordered, tracks),
            "duration_ms": dur, "warnings": warnings, "diag": diag, "mix": mix, "targets":
            {k: round(v, 2) for k, v in targets.items()}, "theme_masses": plan["masses"],
            "pool_size": len(cands),
            # Les mieux placés (pour la note de thème par l'IA)
            "candidates": [x for x, _ in sorted(cands.items(), key=lambda kv: -kv[1][0])[:150]],
            **({"seed": {**{k: sd[k] for k in ("kind", "id", "label")}, **({"auto": True} if sd.get("auto") else {}),
                         **({"labels": sd["labels"], "ids": [m["id"] for m in sd["members"]]} if sd.get("members") else {}),
               **({"note": sd["note"]} if sd.get("note") else {})}}
               if sd else {})}


class _Songs:
    """Morceaux déjà pris, toutes versions confondues : même titre (sans
    « Remastered », « feat. »…) — ou, chez un même artiste, un titre qui
    contient l'autre (« Inception: Time - Orchestra Version » ≈ « Time »)."""
    def __init__(self):
        self.titles, self.by_artist = set(), {}

    @staticmethod
    def _key(t):
        return norm_title(t.get("name")), norm((t.get("artist_names") or [""])[0])

    def add(self, t):
        nt, a = self._key(t)
        if len(nt) >= 6:
            self.titles.add(nt)
        self.by_artist.setdefault(a, []).append(nt)

    def has(self, t) -> bool:
        nt, a = self._key(t)
        if len(nt) >= 6 and nt in self.titles:
            return True
        for o in self.by_artist.get(a, []):
            if o == nt or (min(len(o), len(nt)) >= 4 and (o in nt or nt in o)) or (len(_loose(nt)) >= 4 and _loose(o) == _loose(nt)):
                return True
        return False


_ARTICLES = {"le", "la", "les", "l", "un", "une", "des", "the", "a", "an", "el", "los", "las", "der", "die", "das"}


def _loose(nt: str) -> str:
    """« Les nains de jardin » ≈ « Nains de jardins » (même artiste) : sans
    articles ni pluriels."""
    return " ".join(w.rstrip("sx") for w in nt.replace("'", " ").split() if w not in _ARTICLES)


def clean_note(nt: dict) -> dict:
    """Une demande (message d'une playlist, texte du matin, radio) sous la
    forme qu'utilise le moteur (5.36) : des critères mesurables (énergie,
    voix, danse, humeurs, genres, époque, notoriété, langue) et, pour le
    reste, un thème libre (« Noël », « faire le sapin »)."""
    nt = nt or {}
    def num(k, lo, hi):
        try:
            v = int(nt.get(k) or 0)
        except (TypeError, ValueError):
            return 0
        return v if lo <= v <= hi else 0
    return {"energy_shift": 0, "vocals": nt.get("vocals"), "calm": False,  # plus d'énergie demandée (5.58)
            "prefer_families": [f for f in nt.get("prefer_families") or [] if f in FAMILY_FR],
            "avoid_families": [f for f in nt.get("avoid_families") or [] if f in FAMILY_FR],
            "prefer_universes": nt.get("prefer_universes") or [],
            "popularity": nt.get("popularity") or "any",
            "vibe": nt.get("vibe") or "auto", "moods": list(nt.get("moods") or [])[:4], "dance": bool(nt.get("dance")),
            "energy_min": 0, "energy_max": 0,
            "era_from": num("era_from", 1900, 2100), "era_to": num("era_to", 1900, 2100),
            "languages": [l for l in nt.get("languages") or [] if l != "other"],
            "genre_free": bool(nt.get("genre_free")),
            "theme": (nt.get("theme") or "").strip()[:60],
            "theme_tracks": [x for x in nt.get("theme_tracks") or [] if x.get("artist") and x.get("title")][:24],
            "summary": nt.get("summary") or ""}


def plan_note(intent, ctx):
    """Le message propre à une playlist (« rock doux », « underground ») ou
    son moment, sous une forme commune ; None sinon."""
    note = (intent.get("notes") or {}).get(ctx) or (intent.get("moments") or {}).get(ctx)
    # Réponses du matin (énergie, ce que tu as écrit en fin de questions) :
    # elles agissent sur le choix des titres comme le message d'une playlist
    # (5.34), pas seulement sur la plage d'énergie visée
    g = {}
    if intent.get("energy_shift"):
        g["energy_shift"] = intent["energy_shift"]
        if intent["energy_shift"] < 0:
            g["calm"] = True
    own = (intent.get("moments") or {}).get(ctx)
    for k, v in (intent.get("moment") or ({} if own else intent.get("moment_default")) or {}).items():
        if v not in (None, "any", False):
            g[k] = v
    if intent.get("vibe") not in (None, "auto"):
        g["vibe"] = intent["vibe"]
    if intent.get("moods"):
        g["moods"] = intent["moods"]
    if intent.get("dance"):
        g["dance"] = True
    if not note and not g:
        return None
    out = {"prefer_families": [], "avoid_families": [], **g}
    for k, v in (note or {}).items():
        if v not in (None, "any", "auto", [], 0, False, "") or k not in out:
            out[k] = v
    se = (intent.get("_seed_energy") or {}).get(ctx)
    if se:
        out["seed_energy"] = se
    # Plus d'énergie demandée (5.58) : partie d'un titre, une playlist est à
    # son image ; seule compte la proximité avec lui (son, scène, énergie du
    # titre). « Plus calme », « planant » ou « à fond » ne retirent plus un titre
    for k in NO_ENERGY:
        out.pop(k, None)
    if not any(v not in (None, "any", "auto", [], 0, False, "") for k, v in out.items()
               if k not in ("prefer_families", "avoid_families", "seed_energy")):
        return None
    return out


NO_ENERGY = ("energy_shift", "calm", "energy_min", "energy_max")




def note_families(note) -> list:
    """Genres qu'un message fait accepter en plus de ceux du titre."""
    if not note:
        return []
    return list(note.get("prefer_families") or [])


def _note_bonus(t, note) -> float:
    if not note:
        return 0.0
    f = t["f"]
    fams = {f.get("family"), f.get("family2")}
    b = 0.0
    if fams & set(note.get("prefer_families") or []):
        b += 0.8
    elif note.get("prefer_families"):
        b -= 0.3
    if fams & set(note.get("avoid_families") or []):
        b -= 1.2
    if universe_of(f) in (note.get("prefer_universes") or []):
        b += 0.3
    # Ce que tu as demandé en mots compte vraiment (« doux », « plus énergique »).
    # Par rapport au titre de départ (5.34) : « plus intense » depuis un titre
    # déjà à 4 vise 5, pas « au moins 3 » ; « plus calme » vise un cran dessous
    # et un fond doux ne dépasse pas l'énergie du titre
    e, h = f.get("energy") or 3, f.get("heaviness") or 2
    se = note.get("seed_energy") or 3
    shift = note.get("energy_shift") or 0
    if note.get("calm"):
        b -= 0.7 * max(0, e - 3) + 0.6 * max(0, h - 2) + 0.6 * max(0, e - se)
    if shift < 0:
        b -= 1.2 * max(0, e - (max(2, se - 1) + 0.5))
    elif shift > 0:
        b -= 1.2 * max(0, min(5, se + 1) - e)
    # Ambiance et humeurs dites en mots (« mélancolique », « soirée pluvieuse »).
    # Déjà jugées par l'IA sur la demande entière (5.58) : son jugement
    # remplace ces étiquettes, plus grossières (« planant » → rêveur, paisible
    # écartait « The Line », que l'IA trouve planante) ; pas compté deux fois
    judged = (note.get("ask_scores") or {}).get(t.get("id")) is not None
    if not judged and note.get("vibe") not in (None, "auto"):
        b += 1.6 * vibe_score(f, note["vibe"])
    if note.get("moods") and not judged:
        hits = len(set(f.get("moods") or []) & set(note["moods"]))
        b += 0.7 * min(2, hits) if hits else -0.4
    if note.get("dance"):
        b += 0.5 * ((f.get("danceability") or 3) - 3) - 0.4 * max(0, 3 - e)
    # Voix (5.26) : instrumental = sans chant ; « peu de chant » = voix
    # discrètes ou en retrait, un titre chanté passe si les paroles n'y sont
    # pas au premier plan ; « chanté » = des voix, et des paroles qui comptent
    v, lf = f.get("vocals"), f.get("lyrics_focus") or 0
    if note.get("vocals") == "instrumental":
        b += {"vocal": -2.4, "sparse": -0.3}.get(v, 0.5)
    elif note.get("vocals") == "fewer":
        b += {"vocal": -0.4 - 0.3 * lf, "sparse": 0.3}.get(v, 0.3)
    elif note.get("vocals") == "vocal":
        b += {"instrumental": -0.9, "sparse": -0.3}.get(v, 0.1 * lf)
    # « Underground » : la notoriété de l'artiste (popularité Spotify) freine
    # fort les stars (Eminem ~88 : −1,6 ; un artiste à 50 : rien)
    fame = t.get("fame")
    # (5.34) deux fois plus fort : avant, « Connus » / « Peu connus » ne
    # bougeaient presque rien face à la scène
    if fame is not None and note.get("popularity") == "underground":
        b -= 0.1 * max(0, fame - 50) + (1.0 if fame >= 80 else 0)
    elif fame is not None and note.get("popularity") == "known":
        b -= 0.08 * max(0, 60 - fame) + (1.0 if fame < 30 else 0)
    if note.get("popularity") == "known" and t.get("pop") is not None:
        # « Connus », « cultes » : la chanson elle-même (5.55), pas seulement
        # l'artiste ; un titre d'album d'un groupe connu recule
        b -= 0.04 * max(0, 45 - t["pop"])
    # Bornes d'énergie absolues (« planant », « pour s'endormir », « à fond »)
    if note.get("energy_max"):
        b -= 0.8 * max(0, e - note["energy_max"])
        if note["energy_max"] <= 2:
            b -= 0.5 * max(0, h - 2)  # rien de frontal dans un fond calme
    if note.get("energy_min"):
        b -= 0.8 * max(0, note["energy_min"] - e)
    # Époque et langue demandées
    if note.get("era_from") and (note.get("ask_scores") or {}).get(t.get("id"), 0) < 2:
        y = _year(t)
        if y:
            b -= 0.12 * max(0, note["era_from"] - y, y - (note.get("era_to") or 2100))
    if note.get("languages"):
        lg = _lang(t)
        if lg and f.get("vocals") != "instrumental":
            b += 0.4 if lg in note["languages"] else -0.6
    # Thème libre (« Noël ») : les titres trouvés pour lui, et la note que
    # l'IA donne à chaque candidat (0 = hors sujet, 3 = en plein dedans)
    if note.get("theme"):
        if t["id"] in (note.get("theme_ids") or ()):
            b += 0.6
        sc = (note.get("theme_scores") or {}).get(t["id"])
        if sc is not None:
            b += 0.8 * sc - (1.0 if sc == 0 else 0)
    # Toute demande écrite jugée par l'IA (5.49) : « exactement ça » passe devant
    sc = (note.get("ask_scores") or {}).get(t.get("id"))
    if sc is not None:
        b += 0.7 * (sc - 1) - (1.0 if sc == 0 else 0)
    return b


def _jokers(n, ctx_fits, cands, tracks, explain, centroid, day_used, art_n, art_cap, params, rng, fam_n, add,
            theme=None, ctx=None, songs=None):
    """Titres que tu aimes mais qui sortent du thème (genre rare, inclassable,
    underground…) : sans ça ils ne seraient jamais proposés. Conditions : ils
    conviennent au CONTEXTE (le contexte prime toujours), leur son reste
    proche de la playlist, et ils comptent pour toi (like + écoute, statut,
    ou famille trop rare pour devenir un jour le thème d'une playlist)."""
    picks = []
    for tid, fit in ctx_fits.items():
        if tid in cands or tid in explain or tid in day_used or (songs and songs.has(tracks[tid])):
            continue
        t = tracks[tid]
        if not t.get("liked"):
            continue
        a_n = max([art_n.get(a, 0) for a in t.get("artist_ids") or []] or [0])
        if a_n >= art_cap:
            continue
        f = t["f"]
        comp = t["_comp"]
        # Seulement les vrais « hors cases » : genre absent/rare de ta
        # bibliothèque, ou classement incertain. Un titre pop ne sert jamais
        # de joker dans une playlist rock.
        rare = (f.get("family") == "other" or fam_n.get(f.get("family"), 0) < 15
                or f.get("_confidence", 0.6) < 0.5)
        if not rare:
            continue
        # Même hors des cases, il doit rester dans l'univers de la playlist
        if theme and (theme_coherence(f, theme) < 0.3 or _far_universe(f, theme)):
            continue
        personal = max(comp["priority"], comp["affinity"], comp["wave"])
        sim = sound_sim(t["_vec"], centroid, (params.get("audio") or {}).get("emb_weight", 0.5)) if centroid else 0.6
        if sim < 0.6:
            continue
        score = (sim + 0.6 * personal + 0.3 * comp["freshness"]
                 - 0.8 * comp["repetition"] + 0.5 * fit + rng.gauss(0, 0.25)
                 - 0.5 * length_penalty(t, ctx, params))
        picks.append((score, tid))
    picks.sort(reverse=True)
    for score, tid in picks[:n]:
        add(tid, score, joker=True)


def _subgenre(f: dict):
    sg = (f.get("subgenre") or "").strip().lower()
    return sg if sg and sg != (f.get("family") or "") else None


def _year(t: dict):
    """Année de sortie (None si inconnue ou suspecte)."""
    y = t.get("_y")
    if y is None:
        try:
            y = int((t.get("release_date") or "")[:4])
        except ValueError:
            y = 0
        y = y if 1900 < y < 2100 else 0
        t["_y"] = y
    return y or None


def _lang(t: dict):
    f = t.get("f") or {}
    return t.get("lang") if t.get("lang") and f.get("vocals") != "instrumental" else None


def length_penalty(t: dict, ctx: str, params: dict) -> float:
    """∈ [0,1] : interludes d'une minute ou morceaux fleuves, selon le
    contexte. Jamais une exclusion, seulement un frein."""
    if not ctx:
        return 0.0
    lo, hi = (params.get("track_length") or {}).get(ctx, (60, 600))
    s = (t.get("duration_ms") or 200000) / 1000
    if s < lo:
        return min(1.0, (lo - s) / 45)
    if s > hi:
        return min(1.0, (s - hi) / 180)
    return 0.0


def family_mix(ids, tracks) -> list:
    """[(famille, part)] pondéré par la durée, du plus au moins présent."""
    tot, by = 0, {}
    for tid in ids:
        t = tracks[tid]
        d = t.get("duration_ms") or 200000
        fam = (t.get("f") or {}).get("family") or "other"
        by[fam] = by.get(fam, 0) + d
        tot += d
    return [[f, round(v / tot, 2)] for f, v in sorted(by.items(), key=lambda x: -x[1])] if tot else []


# ------------------------------------------------------------------ ordre
_FLOW = {"workout": "ascending", "morning": "ascending", "chill": "descending",
         "drive": "arc", "party": "arc", "social": "arc", "commute": "arc", "focus": "flat"}


def _order(ctx, ids, tracks, rng, ew=0.5, first=None, flow=None):
    """Ordre de lecture : des enchaînements doux (chaque titre proche du
    précédent : son, genre, énergie) tout en suivant la courbe d'énergie du
    moment (montée pour le sport, descente pour la détente…). Chemin glouton
    puis améliorations locales (2-opt)."""
    n = len(ids)
    if n < 3:
        return ids[:]
    flow = flow or _FLOW.get(ctx, "flat")
    en = {t: (tracks[t]["f"].get("energy") or 3) for t in ids}
    vec = {t: tracks[t].get("_vec") or sound_vec(tracks[t]) for t in ids}
    fam = {t: tracks[t]["f"].get("family") for t in ids}
    sub = {t: _subgenre(tracks[t]["f"]) for t in ids}
    lo, hi = min(en.values()), max(en.values())

    def target(i):  # énergie visée à la position i
        x = i / (n - 1)
        if flow == "ascending":
            return lo + (hi - lo) * x
        if flow == "descending":
            return hi - (hi - lo) * x
        if flow == "arc":
            return lo + (hi - lo) * (1 - abs(2 * x - 1))
        return None

    cache = {}

    def jump(a, b):  # coût d'un enchaînement a → b
        k = (a, b) if a < b else (b, a)
        if k not in cache:
            c = 1 - sound_sim(vec[a], vec[b], ew)
            c += 0.35 * (1 - family_similarity(fam[a], fam[b]))
            c += 0.12 * abs(en[a] - en[b])
            if sub[a] and sub[a] == sub[b]:
                c -= 0.1
            if set(tracks[a].get("artist_ids") or []) & set(tracks[b].get("artist_ids") or []):
                c += 0.8  # même artiste à la suite
            cache[k] = c
        return cache[k]

    def place(t, i):
        tg = target(i)
        return 0.0 if tg is None else 0.25 * abs(en[t] - tg)

    # Départ : le titre le plus proche de l'énergie visée au début (ou au hasard)
    t0 = target(0)
    if first in en:
        start = first  # la playlist démarre par ton titre, la suite s'enchaîne à partir de lui
    else:
        start = min(ids, key=lambda t: abs(en[t] - t0) + rng.uniform(0, 0.4)) if t0 is not None else rng.choice(ids)
    seq, left = [start], set(ids) - {start}
    while left:
        i = len(seq)
        nxt = min(left, key=lambda t: jump(seq[-1], t) + place(t, i) + rng.uniform(0, 0.05))
        seq.append(nxt)
        left.discard(nxt)
    # 2-opt : on retourne un segment si ça diminue le coût (calcul incrémental)
    for _ in range(6):
        improved = False
        for i in range(1, n - 1):
            for j in range(i + 1, n):
                d = jump(seq[i - 1], seq[j]) - jump(seq[i - 1], seq[i])
                if j + 1 < n:
                    d += jump(seq[i], seq[j + 1]) - jump(seq[j], seq[j + 1])
                if flow != "flat":
                    d += sum(place(seq[j - k], i + k) - place(seq[i + k], i + k) for k in range(j - i + 1))
                if d < -1e-9:
                    seq[i:j + 1] = seq[i:j + 1][::-1]
                    improved = True
        if not improved:
            break
    return seq


# ------------------------------------------------------------------ noms
def _qualifier(res, tracks, vibe):
    """Nom d'après ce que la playlist CONTIENT (pas d'après le thème visé au
    départ) : famille majoritaire en durée si elle dépasse 40 %, sinon
    univers majoritaire (≥ 55 %), sinon l'ambiance ou l'énergie."""
    ctx = res["context"]
    if ctx in ("focus", "chill") and vibe in VIBE_WORD:
        return VIBE_WORD[vibe]
    mix = res.get("families") or family_mix(res["tracks"], tracks)
    if mix and mix[0][1] >= 0.4 and mix[0][0] != "other":
        fam = mix[0][0]
        return FAMILY_WORD.get(fam) or UNIVERSE_WORD.get(FAMILIES.get(fam, "songs"), "mix")
    uni = {}
    for fam, share in mix:
        u = FAMILIES.get(fam, "songs")
        uni[u] = uni.get(u, 0) + share
    if uni:
        u, share = max(uni.items(), key=lambda x: x[1])
        if share >= 0.55:
            return UNIVERSE_WORD.get(u, "mix")
    if vibe in VIBE_WORD:
        return VIBE_WORD[vibe]
    ids = res["tracks"]
    e = sum((tracks[t]["f"].get("energy") or 3) for t in ids) / len(ids) if ids else 3
    return "calme" if e < 2.6 else "énergique" if e > 3.8 else "éclectique"


# Moment d'écoute deviné pour une playlist autour d'un titre (5.16) : jamais
# demandé, seulement annoncé dans le nom et la description
MOMENT_PHRASE = {
    "focus": "pour te concentrer", "drive": "pour la route", "workout": "pour te dépenser",
    "chill": "pour te poser", "social": "en fond, avec du monde", "party": "pour faire la fête",
    "morning": "pour bien démarrer",
}
MOMENT_WHEN = {
    "focus": "travailler ou lire", "drive": "la route", "workout": "le sport", "chill": "te poser",
    "social": "un fond sonore quand il y a du monde", "party": "faire la fête", "morning": "démarrer la journée",
}


def guess_moments(ids, tracks) -> list:
    """Moments où la playlist irait le mieux, du plus au moins adapté (les
    deux premiers si proches) : moyenne du jugement de chaque titre."""
    score = {}
    fs = [tracks[t]["f"] for t in ids if tracks.get(t, {}).get("f")]
    if not fs:
        return ["chill"]
    for c in MOMENT_PHRASE:
        score[c] = sum(context_fit(f, c)[0] for f in fs) / len(fs)
    ranked = sorted(score, key=lambda c: -score[c])
    return ranked[:2] if score[ranked[1]] >= score[ranked[0]] - 0.05 else ranked[:1]


def _name_all(results, tracks, vibe):
    seen = set()
    for r in results:
        if is_sound(r["context"]) and r.get("seed"):
            # Nom = ce que la playlist contient + quand l'écouter (deviné)
            r["moments"] = [r["moment_hint"]] if r.get("moment_hint") in MOMENT_PHRASE \
                else guess_moments(r["tracks"], tracks)
            q = _qualifier(r, tracks, "auto")
            note = (r["seed"].get("note") or "").strip().rstrip(".")
            if 2 < len(note) <= 32:
                # Ton message (« rock doux ») est le meilleur nom possible
                name = note[:1].upper() + note[1:]
            else:
                name = f"{q[:1].upper()}{q[1:]} {MOMENT_PHRASE[r['moments'][0]]}"
            if name in seen:
                name = f"{q[:1].upper()}{q[1:]} autour de {r['seed']['label']}"
            seen.add(name)
            r["label"] = name
            continue
        name = f"{CONTEXTS[r['context']]['label']} {_qualifier(r, tracks, vibe)}"
        if name in seen:
            name += " " + (VIBE_WORD.get(vibe) or "bis")
        seen.add(name)
        r["label"] = name


# ---------------------------------------------------- raisons « humaines »
def why(t: dict, must: bool = False, joker: bool = False) -> list:
    """Pourquoi ce morceau est là, en mots simples (jamais de chiffres)."""
    out = []
    status = (t.get("_prio") or ("normal",))[0]
    if must or status == "must":
        out.append("Indispensable")
    elif status == "favorite":
        out.append("Tu adores")
    elif status == "deepen":
        out.append("À explorer")
    if joker:
        out.append("Hors des cases")
    cat = t.get("_cat")
    comp = t.get("_comp") or {}
    if cat == "wave":
        out.append("Liké récemment")
    elif cat == "rediscovery":
        out.append("Pas écouté depuis longtemps")
    elif cat == "deep_cut" and not t.get("past"):
        out.append("Un artiste que tu connais")
    elif cat == "new_artist" and not t.get("past"):
        out.append("Nouvel artiste")
    elif cat == "heard":
        out.append("Déjà écouté, pas liké")
    if t.get("past"):
        # Écouté autrefois, oublié depuis (5.45) : proposé comme une découverte
        out.append(f"Redécouverte : tu l'écoutais en {t['past']['last']}" if t["past"].get("last")
                   else "Redécouverte")
    # « Du moment » = top des 4 dernières semaines ou écouté ces 14 derniers
    # jours, pas le top de toujours
    if t.get("phase") == "revival":
        out.append("Retour en grâce")
    elif t.get("top_short", 0) >= 0.4 or t.get("plays_14d", 0) >= 3:
        out.append("Dans tes titres du moment")
    elif comp.get("affinity", 0) >= 0.45:
        out.append("Tu l'écoutes souvent")
    disc = t.get("disc") or {}
    if not t.get("liked") and not t.get("heard") and disc.get("reason"):
        out.append(disc["reason"])
    if cat == "familiar" and len(out) == 0:
        out.append("Dans tes likes")
    return out[:3]


# --------------------------------------------------------- explicabilité
def explain_track(t: dict, catalog: dict, params: dict, intent: dict = None) -> dict:
    """Pourquoi un morceau serait retenu ou exclu, contexte par contexte."""
    intent = intent or {}
    out = {"priority": resolve_priority(t, catalog["priorities"]), "contexts": {}}
    if not t.get("f"):
        out["blocked"] = "pas encore classifié"
        return out
    t["_prio"] = out["priority"]
    out["category"] = category(t, catalog, params)
    comp = base_components(t, catalog, params, intent.get("discovery", 0.4))
    t["_cat"], t["_comp"] = out["category"], comp
    out["why"] = why(t)
    out["components"] = {k: round(v, 2) for k, v in comp.items()}
    out["base"] = round(base_score(comp, params, intent.get("discovery", 0.4)), 2)
    for ctx in BASE_CONTEXTS:
        fit, veto = context_fit(t["f"], ctx)
        status = "compatible" if fit >= params["fit_threshold"] else "incompatible"
        out["contexts"][ctx] = {"fit": round(fit, 2), "status": status, **({"veto": veto} if veto else {})}
    if out["priority"][0] == "avoid":
        out["blocked"] = f"marqué « à éviter » (niveau {out['priority'][1]})"
    return out
