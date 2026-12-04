"""Paramètres du moteur — tous ajustables (surchargés par la table settings,
clé 'engine'), rien n'est codé en dur ailleurs.
"""
import copy

DEFAULTS = {
    # --- poids du score (indépendant du contexte), chaque composante ~[0,1]
    "weights": {
        "fit":        1.6,   # compatibilité avec le contexte
        "affinity":   0.9,   # écoutes récentes, tops Spotify, affinité artiste
        "wave":       0.8,   # vague de likes (récente = forte)
        "priority":   0.9,   # favori / incontournable / à approfondir
        "freshness":  0.35,  # pas entendu depuis longtemps
        "repetition": 0.9,   # proposé récemment (pénalité, décroît vite)
        "recent_play": 0.4,  # écouté dans les dernières 36 h (pénalité légère)
        "vibe":       0.6,   # ambiance du jour
        "universe":   0.35,  # univers préférés du jour
        "coherence":  3.0,   # cohérence avec le thème et le son de la playlist (5.14 : 1,2 → 3)
        "quota":      1.4,   # rééquilibrage découverte / familiarité
        "discovery_quality": 0.5,
        "noise":      0.18,  # variété entre deux générations
        "redo":       2.0,   # « Refaire » : recul des titres de la version précédente
        "subgenre":   0.35,  # même sous-genre que le reste de la playlist
        "language":   0.25,  # même langue chantée que la majorité de la playlist
        "era":        0.3,   # éloigné de plus de 8 ans de l'époque de la playlist (par tranche de 10 ans)
        "length":     0.5,   # interludes très courts / morceaux très longs
        "fatigue":    1.6,   # lassitude (écoutes + skips récents / tolérance du titre)
        "momentum":   0.3,   # écouté de plus en plus ces 14 derniers jours
        "revival":    0.3,   # revient en grâce après une longue absence
        "moment":     1.2,   # skips concentrés à un moment : frein dans les contextes de ce moment
    },
    # Préférences selon le moment de la journée (1 = oui, 0 = non) : un titre
    # que tu passes surtout le soir n'est freiné que le soir.
    "moment_prefs": 1,
    # « À explorer » : titres encore inconnus distillés, N par jour au plus
    "deepen_per_day": 3,
    "tz": "Europe/Paris",
    # part de la similarité sonore (vs famille) dans la cohérence de remplissage
    "sound_weight": 0.7,
    # cohésion : part de la proximité avec les plus proches voisins (vs le
    # centre de la playlist) ; évite les titres « moyens » qui vont partout
    "cohesion_local": 0.6,
    # durées de titre bienvenues par contexte, en secondes (en dehors : frein doux)
    "track_length": {
        "focus": [45, 720], "chill": [50, 660], "drive": [75, 480], "party": [75, 420],
        "social": [70, 480], "workout": [75, 480], "commute": [70, 480], "morning": [70, 420],
        "sound1": [50, 600], "sound2": [50, 600], "sound3": [50, 600], "sound4": [50, 600],
    },
    # Playlists autour d'un titre : nombre de plus proches voisins (en son)
    # retenus avant les autres critères
    "sound_neighbours": 120,
    "fit_threshold": 0.5,       # en dessous : morceau incompatible avec le contexte
    "must_fit_threshold": 0.6,  # un incontournable n'est placé que si vraiment compatible
    "coherence_floor": 0.6,     # en dessous : morceau hors-thème, exclu
    "coherence_relaxed": 0.45,   # plancher si le thème strict ne remplit pas la durée minimale
    "min_minutes": 45,
    "min_tracks": 30,           # au moins ~30 titres (dans la limite de 1,6 × la durée visée)
    "slots": 5,                 # emplacements Spotify fixes (≥ max_playlists)
    # « Jokers » : titres que tu aimes mais qui ne rentrent dans aucune case
    # (genre rare, inclassable). Glissés de temps en temps s'ils collent au
    # contexte et au son de la playlist. Par heure de playlist ; 0 = jamais.
    "wildcards_per_hour": 1,
    "max_playlists": 4,
    "durations": {               # minutes cibles par contexte (≥ min_minutes)
        "focus": 120, "drive": 70, "workout": 60, "chill": 75,
        "social": 120, "party": 120, "commute": 45, "morning": 50,
        "sound1": 80, "sound2": 80, "sound3": 80, "sound4": 80,
    },
    # part de nouveauté qu'un contexte tolère (multiplie l'envie de découverte)
    "novelty_factor": {
        "focus": 0.6, "drive": 1.0, "workout": 0.8, "chill": 0.8,
        "social": 0.45, "party": 0.4, "commute": 1.0, "morning": 0.8,
        "sound1": 0.8, "sound2": 0.8, "sound3": 0.8, "sound4": 0.8,
    },
    # vagues de likes
    "waves": {
        "gap_days": 3,        # un trou de plus de N jours sans like = nouvelle vague
        "max_span_days": 21,  # une vague ne s'étale pas au-delà
        "half_life_days": 45, # demi-vie de la pondération
        "floor": 0.12,        # importance résiduelle des vieilles vagues
        "recent_threshold": 0.45,  # au-dessus : catégorie « vague récente »
    },
    "rediscovery": {"min_age_days": 120, "unheard_days": 60},
    "repetition_half_life_days": 2.5,
    "plays_half_life_days": 45,
    "artist": {
        "per_hour": 3,          # plafond dur : titres d'un même artiste par heure de playlist
        "soft_penalty": 0.35,   # pénalité par titre supplémentaire du même artiste
        "day_penalty": 0.12,    # artiste déjà présent dans une autre playlist du jour
    },
    "wave_soft_cap": 4,         # au-delà, chaque titre d'une même vague est pénalisé
    "duplicate_penalty": 0.9,   # morceau déjà dans une autre playlist du jour (× (1 − familiarité))
    "confidence": {"high": 0.75, "medium": 0.6, "low": 0.4, "human": 0.9, "consolidated": 0.95},
    # Analyse audio (Essentia) : 1 = utilisée, 0 = IA seule. emb_weight = part
    # de l'empreinte audio dans la ressemblance sonore ; confidence = confiance
    # dans une valeur entendue tant que la calibration n'a pas tranché ;
    # calib_min = arbitrages nécessaires avant de calibrer.
    "audio": {"use": 1, "emb_weight": 0.5, "confidence": 0.7, "unknown_floor": 0.5, "calib_min": 50},
}


def merged(overrides: dict = None) -> dict:
    p = copy.deepcopy(DEFAULTS)

    def deep(dst, src):
        for k, v in (src or {}).items():
            if isinstance(v, dict) and isinstance(dst.get(k), dict):
                deep(dst[k], v)
            else:
                dst[k] = v
    deep(p, overrides or {})
    return p
