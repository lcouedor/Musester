"""Compatibilité morceau ↔ contexte, ambiance du jour, cohérence de thème.

Règle fondamentale du brief : le contexte prime sur les préférences. Le fit
est calculé ici SANS aucune notion de priorité personnelle ; le moteur exclut
tout morceau sous le seuil, quel que soit son statut.
"""
import math
from engine.vocab import FAMILIES, universe_affinity, family_similarity

# Ambiances mal venues dans un contexte : pénalité retirée du fit (somme
# plafonnée à 0,5 ; moitié moins pour un instrumental, où l'ambiance pèse
# moins que la voix). Ex. un titre épique et triomphant n'aide pas à bosser.
MOOD_PENALTY = {
    "focus":   {"aggressive": .4, "epic": .3, "triumphant": .3, "tense": .25, "euphoric": .25, "festive": .2},
    "chill":   {"aggressive": .4, "tense": .25, "festive": .15, "epic": .15},
    "morning": {"dark": .3, "aggressive": .3, "tense": .15, "melancholic": .1},
    "social":  {"dark": .2, "tense": .15},
    "party":   {"melancholic": .25, "dark": .2, "introspective": .2, "peaceful": .2},
    "workout": {"peaceful": .25, "melancholic": .2, "dreamy": .15},
    "drive":   {"peaceful": .1},
    "commute": {},
}
# Correction humaine graduée (« Convient pour ») → fit
FORCED_FIT = {3: 0.9, 2: 0.7, 1: 0.55}


def mood_penalty(f: dict, ctx: str) -> float:
    table = MOOD_PENALTY.get(ctx) or {}
    pen = min(0.5, sum(table.get(m, 0) for m in f.get("moods") or []))
    return pen * (0.5 if f.get("vocals") == "instrumental" else 1.0)

# Profils : plages idéales (ordinales) + préférences catégorielles + vetos.
# Plage [lo, hi] : 1.0 dedans, -0.45 par unité hors plage.
PROFILES = {
    "focus": {
        "ranges": {"energy": (1, 3), "heaviness": (1, 2), "lyrics_focus": (0, 0), "danceability": (1, 3)},
        "cats": {"vocals": {"instrumental": 1.0, "sparse": 0.75, "vocal": 0.3},
                 "tempo": {"slow": 0.9, "mid": 1.0, "fast": 0.55}},
        "veto": lambda f: f["heaviness"] >= 4 or f["energy"] >= 5 or (f["vocals"] == "vocal" and f["lyrics_focus"] >= 2),
    },
    "drive": {
        "ranges": {"energy": (3, 5), "heaviness": (1, 5), "danceability": (2, 5)},
        "cats": {"vocals": {"instrumental": 0.6, "sparse": 0.8, "vocal": 1.0},
                 "tempo": {"slow": 0.45, "mid": 1.0, "fast": 1.0}},
        "veto": lambda f: f["energy"] <= 1,
    },
    "workout": {
        "ranges": {"energy": (4, 5), "danceability": (3, 5)},
        "cats": {"tempo": {"slow": 0.1, "mid": 0.7, "fast": 1.0},
                 "vocals": {"instrumental": 0.8, "sparse": 0.9, "vocal": 1.0}},
        "veto": lambda f: f["energy"] <= 2 or f["tempo"] == "slow",
    },
    "chill": {
        "ranges": {"energy": (1, 3), "heaviness": (1, 2), "danceability": (1, 3)},
        "cats": {"tempo": {"slow": 1.0, "mid": 0.85, "fast": 0.35}},
        "veto": lambda f: f["heaviness"] >= 4 or f["energy"] >= 5,
    },
    "social": {
        "ranges": {"energy": (2, 4), "heaviness": (1, 2), "danceability": (2, 5), "valence": (2, 5)},
        "cats": {"tempo": {"slow": 0.6, "mid": 1.0, "fast": 0.8}},
        "veto": lambda f: f["heaviness"] >= 4 or "aggressive" in f["moods"],
    },
    "party": {
        "ranges": {"energy": (4, 5), "danceability": (4, 5), "valence": (3, 5)},
        "cats": {"tempo": {"slow": 0.1, "mid": 0.7, "fast": 1.0}},
        "veto": lambda f: f["energy"] <= 2 or f["danceability"] <= 2,
    },
    "commute": {
        "ranges": {"energy": (2, 4), "heaviness": (1, 4)},
        "cats": {"tempo": {"slow": 0.7, "mid": 1.0, "fast": 0.9}},
        "veto": lambda f: False,
    },
    "morning": {
        "ranges": {"energy": (2, 4), "valence": (3, 5), "heaviness": (1, 3)},
        "cats": {"tempo": {"slow": 0.6, "mid": 1.0, "fast": 0.8}},
        "veto": lambda f: f["heaviness"] >= 5 or f["valence"] <= 1,
    },
}


def _range_score(v, lo, hi):
    if v is None:
        return 0.6
    if lo <= v <= hi:
        return 1.0
    d = lo - v if v < lo else v - hi
    return max(0.0, 1.0 - 0.45 * d)


def context_fit(f: dict, ctx: str, energy_shift: float = 0.0) -> tuple:
    """(fit ∈ [0,1], raison si veto). Mélange le jugement direct de l'IA
    (contexts[ctx] ∈ 0..3) et le profil calculé sur les caractéristiques."""
    prof = PROFILES.get(ctx)
    if prof is None:
        # Playlist « autour d'un titre » : jugée sur le son (sound_fit), pas
        # ici ; valeur neutre pour les appels génériques
        return 0.7, None
    forced = (f.get("_ctx_forced") or {}).get(ctx)
    if forced is not None:
        # Correction humaine : elle prime sur l'IA et sur le profil calculé.
        # 3 = idéal, 2 = possible, 1 = à la rigueur, 0 = exclu.
        lvl = 3 if forced is True else int(forced or 0)
        return (FORCED_FIT[min(3, lvl)], None) if lvl > 0 else (0.0, "exclu par toi")
    if prof["veto"](f):
        return 0.0, "incompatible (veto du profil)"
    parts = []
    for feat, (lo, hi) in prof["ranges"].items():
        if feat == "energy" and energy_shift:
            lo, hi = max(1, lo + energy_shift), min(5, hi + energy_shift)
            lo, hi = min(lo, hi), max(lo, hi)
        parts.append(_range_score(f.get(feat), lo, hi))
    for feat, table in prof["cats"].items():
        parts.append(table.get(f.get(feat), 0.6))
    profile = sum(parts) / len(parts) if parts else 0.5
    ai = (f.get("contexts") or {}).get(ctx)
    ai = (ai / 3.0) if isinstance(ai, (int, float)) else profile
    fit = 0.5 * ai + 0.5 * profile
    # Le jugement direct de l'IA à 0 est un signal fort de non-pertinence
    if ai == 0:
        fit = min(fit, 0.4)
    # Faible connaissance du morceau → légère prudence
    conf = f.get("_confidence", 0.6)
    fit -= 0.08 * max(0.0, 0.6 - conf)
    fit -= mood_penalty(f, ctx)
    return max(0.0, min(1.0, fit)), None


# Ambiance du jour : cible (valeurs idéales) + moods favorisés
VIBE_TARGETS = {
    "soft":        {"energy": 2, "valence": 3, "heaviness": 1, "moods": {"peaceful", "dreamy", "warm", "romantic"}},
    "upbeat":      {"energy": 4, "valence": 4.5, "moods": {"uplifting", "euphoric", "playful", "festive", "groovy"}},
    "intense":     {"energy": 4.7, "heaviness": 4, "moods": {"aggressive", "epic", "tense", "triumphant"}},
    "melancholic": {"valence": 1.8, "energy": 2.5, "moods": {"melancholic", "nostalgic", "introspective", "dark"}},
    "epic":        {"energy": 4, "moods": {"epic", "triumphant", "tense", "mysterious"}},
}


def vibe_score(f: dict, vibe: str) -> float:
    """∈ [-0.5, 0.5] ; 0 si 'auto'."""
    t = VIBE_TARGETS.get(vibe)
    if not t:
        return 0.0
    s, n = 0.0, 0
    for feat in ("energy", "valence", "heaviness"):
        if feat in t and f.get(feat) is not None:
            s += 1 - min(1.0, abs(f[feat] - t[feat]) / 2.5)
            n += 1
    base = s / n if n else 0.5
    mood_hit = len(set(f.get("moods") or []) & t["moods"])
    base = 0.7 * base + 0.3 * min(1.0, mood_hit / 1.5)
    return base - 0.5


def universe_of(f: dict) -> str:
    return FAMILIES.get(f.get("family"), "songs")


def universe2_of(f: dict):
    fam2 = f.get("family2")
    return FAMILIES.get(fam2) if fam2 and fam2 != "none" else None


def theme_coherence(f: dict, theme: str) -> float:
    """Compatibilité d'un morceau avec la famille-cœur d'une playlist.
    La famille secondaire compte un peu moins que la principale."""
    c = family_similarity(f.get("family"), theme)
    fam2 = f.get("family2")
    if fam2 and fam2 != "none":
        c = max(c, 0.85 * family_similarity(fam2, theme))
    return c


def sound_vector(f: dict) -> tuple:
    """Petit vecteur numérique pour la cohérence sonore à l'intérieur d'un thème."""
    tex = f.get("texture")
    return (
        (f.get("energy") or 3) / 5,
        (f.get("valence") or 3) / 5,
        (f.get("heaviness") or 2) / 5,
        {"instrumental": 0.0, "sparse": 0.5, "vocal": 1.0}.get(f.get("vocals"), 0.7),
        {"slow": 0.0, "mid": 0.5, "fast": 1.0}.get(f.get("tempo"), 0.5),
        1.0 if tex == "orchestral" else 0.0,
        1.0 if tex == "electronic" else 0.0,
        1.0 if tex == "acoustic" else 0.0,
    )


def sound_similarity(v: tuple, centroid: tuple) -> float:
    d = sum((a - b) ** 2 for a, b in zip(v, centroid)) ** 0.5
    return max(0.0, 1.0 - d / 1.6)


# --- Son d'un titre : vecteur des caractéristiques + empreinte audio --------
# L'empreinte (Essentia, centrée sur ta bibliothèque) capte le grain du son,
# que les 8 caractéristiques résument mal ; un titre sans analyse audio n'a
# que le vecteur, et la similarité retombe alors sur lui seul.
EMB_WEIGHT = 0.5


def sound_vec(t: dict) -> tuple:
    return (sound_vector(t["f"]), t.get("emb"))


def sound_mean(vs: list) -> tuple:
    vs = [v for v in vs if v]
    if not vs:
        return None
    feats = tuple(sum(x) / len(vs) for x in zip(*[v[0] for v in vs]))
    embs = [v[1] for v in vs if v[1]]
    emb = None
    if embs:
        m = [sum(x) for x in zip(*embs)]
        n = math.sqrt(sum(x * x for x in m)) or 1.0
        emb = tuple(x / n for x in m)  # normée une fois : sound_sim n'a plus qu'un produit scalaire
    return (feats, emb)


def sound_sim(v: tuple, c: tuple, emb_weight: float = EMB_WEIGHT) -> float:
    s = sound_similarity(v[0], c[0])
    if v[1] and c[1] and emb_weight > 0:
        cos = sum(a * b for a, b in zip(v[1], c[1]))
        # cos ≈ 0 pour deux titres quelconques, ≥ 0,5 pour deux titres proches
        s2 = max(0.0, min(1.0, 0.6 + 0.6 * cos))
        s = (1 - emb_weight) * s + emb_weight * s2
    return s


# --- Playlist « autour d'un titre » ----------------------------------------
# Pas de moment d'écoute fixe : un titre va dans la playlist s'il SONNE comme
# le titre de départ (empreinte + caractéristiques), à une énergie voisine,
# avec les ajustements éventuels du moment décrit en texte libre.
VOCAL_PREFS = {
    "instrumental": {"instrumental": 1.0, "sparse": 0.75, "vocal": 0.25},
    "fewer": {"instrumental": 1.0, "sparse": 0.9, "vocal": 0.6},
    "vocal": {"instrumental": 0.4, "sparse": 0.75, "vocal": 1.0},
}


def sound_profile(seed_f: dict, vec: tuple, energy_shift: float = 0, moment: dict = None) -> dict:
    moment = moment or {}
    e0 = seed_f.get("energy") or 3
    lo, hi = e0 - 1 + energy_shift, e0 + 1 + energy_shift
    if moment.get("energy_min"):
        lo = max(lo, moment["energy_min"]) if moment["energy_min"] <= hi else moment["energy_min"]
    if moment.get("energy_max"):
        hi = min(hi, moment["energy_max"]) if moment["energy_max"] >= lo else moment["energy_max"]
    lo, hi = max(1, min(lo, hi)), min(5, max(lo, hi))
    return {"vec": vec, "energy": (lo, hi), "vocals": VOCAL_PREFS.get(moment.get("vocals")),
            "calm": bool(moment.get("calm")), "strict": bool(moment.get("strict"))}


def sound_fits(pool, prof: dict, emb_weight: float = EMB_WEIGHT, keep: int = 120) -> dict:
    """{id: fit} pour une playlist autour d'un titre. Le seuil s'adapte au
    titre de départ : on garde ses ~`keep` plus proches voisins de ta
    bibliothèque (un titre isolé, comme une musique de film, a des voisins
    moins proches qu'un tube pop, mais il en a quand même). Un titre sans
    empreinte audio doit ressembler davantage (ses caractéristiques seules
    se ressemblent trop facilement)."""
    sims = {}
    has_emb = bool(prof["vec"] and prof["vec"][1])
    for t in pool:
        v = t.get("_vec")
        if not v:
            continue
        sim = sound_sim(v, prof["vec"], emb_weight)
        if has_emb and not v[1]:
            sim = 0.45 + (sim - 0.45) * 0.6
        sims[t["id"]] = (t, sim)
    ranked = sorted((x[1] for x in sims.values()), reverse=True)
    if not ranked:
        return {}
    cut = max(0.5, ranked[min(keep, len(ranked) - 1)])
    hi = max(cut + 0.05, ranked[min(10, len(ranked) - 1)])
    out = {}
    for tid, (t, sim) in sims.items():
        if sim < cut:
            continue
        f = t["f"]
        parts = [_range_score(f.get("energy"), *prof["energy"])]
        if prof.get("vocals"):
            parts.append(prof["vocals"].get(f.get("vocals"), 0.6))
        if prof.get("calm"):
            parts.append(_range_score(f.get("heaviness"), 1, 2))
        closeness = 0.5 + 0.5 * min(1.0, (sim - cut) / (hi - cut))
        pw = 0.5 if prof.get("strict") else 0.25  # demande explicite : le profil pèse plus
        out[tid] = round(closeness * (1 - pw + pw * sum(parts) / len(parts)), 3)
    return out
