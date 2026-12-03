"""Vocabulaire fixe partagé par la classification IA, le moteur et l'UI.

Le moteur ne raisonne jamais sur du texte libre : l'IA classe dans ces
énumérations, le moteur calcule dessus.
"""

# Famille musicale → univers. Les univers servent à la cohérence d'une
# playlist (on évite Hans Zimmer + Electric Callboy), sans enfermer dans un
# genre : un morceau a une famille principale ET une secondaire, et les
# univers voisins restent compatibles à des degrés divers.
FAMILIES = {
    "rock":               "heavy",
    "hard rock":          "heavy",
    "metal":              "heavy",
    "punk":               "heavy",
    "indie/alternative":  "songs",
    "pop":                "songs",
    "pop rock":           "songs",
    "chanson française":  "songs",
    "folk/acoustic":      "songs",
    "country":            "songs",
    "latin":              "songs",
    "k-pop/j-pop":        "songs",
    "musical theatre":    "songs",
    "hip-hop/rap":        "urban",
    "r&b/soul":           "urban",
    "funk/disco":         "urban",
    "electronic":         "electro",
    "dance/edm":          "electro",
    "synthwave":          "electro",
    "lo-fi/chill beats":  "electro",
    "ambient":            "cinematic",
    "film score":         "cinematic",
    "video game music":   "cinematic",
    "classical":          "cinematic",
    "neoclassical/piano": "cinematic",
    "jazz":               "roots",
    "blues":              "roots",
    "reggae":             "roots",
    "world/traditional":  "roots",
    "celtic/folk":        "roots",
    "other":              "songs",
}
FAMILY_LIST = list(FAMILIES)

UNIVERSES = {
    "heavy":     "Rock / métal",
    "songs":     "Pop / chanson / indé",
    "urban":     "Rap / soul / funk",
    "electro":   "Électro",
    "cinematic": "Cinématique / ambient",
    "roots":     "Jazz / folk / monde",
}

_ADJ = {
    ("heavy", "songs"): 0.5, ("heavy", "electro"): 0.35, ("heavy", "cinematic"): 0.25,
    ("heavy", "roots"): 0.3, ("heavy", "urban"): 0.2,
    ("songs", "urban"): 0.5, ("songs", "electro"): 0.45, ("songs", "roots"): 0.55,
    ("songs", "cinematic"): 0.3,
    ("urban", "electro"): 0.55, ("urban", "roots"): 0.45, ("urban", "cinematic"): 0.15,
    ("electro", "cinematic"): 0.5, ("electro", "roots"): 0.2,
    ("cinematic", "roots"): 0.35,
}


def universe_affinity(a: str, b: str) -> float:
    if a == b:
        return 1.0
    return _ADJ.get((a, b)) or _ADJ.get((b, a)) or 0.15


MOODS = ["epic", "melancholic", "euphoric", "nostalgic", "aggressive", "peaceful", "romantic",
         "dreamy", "dark", "uplifting", "playful", "tense", "groovy", "triumphant",
         "introspective", "festive", "warm", "mysterious"]

TEMPOS = ["slow", "mid", "fast"]
VOCALS = ["instrumental", "sparse", "vocal"]
TEXTURES = ["acoustic", "electric", "electronic", "orchestral", "mixed"]

# Contextes d'écoute. `label` sert au nommage des playlists (« Travail calme »).
CONTEXTS = {
    "focus":   {"label": "Travail",  "desc": "Travail / concentration"},
    "drive":   {"label": "Route",    "desc": "Voiture / trajets"},
    "workout": {"label": "Sport",    "desc": "Sport"},
    "chill":   {"label": "Détente",  "desc": "Détente / soirée calme"},
    "social":  {"label": "Fond sonore", "desc": "Fond sonore (invités, jeux…)"},
    "party":   {"label": "Soirée",   "desc": "Fête / ça bouge"},
    "commute": {"label": "Trajet",   "desc": "Transports / marche"},
    "morning": {"label": "Matin",    "desc": "Réveil / matinée"},
}
# Moments « classiques » : jugés par l'IA titre par titre (classification)
CONTEXT_LIST = list(CONTEXTS)
BASE_CONTEXTS = dict(CONTEXTS)
# Playlists « autour d'un titre » (5.15) : pas un moment d'écoute mais un
# son, celui du titre choisi le matin. Clés internes, une par playlist.
SOUND_CONTEXTS = ["sound1", "sound2", "sound3", "sound4"]
for _k in SOUND_CONTEXTS:
    CONTEXTS[_k] = {"label": "Autour de", "desc": "Autour d'un titre"}


def is_sound(ctx) -> bool:
    return ctx in SOUND_CONTEXTS

VIBES = {
    "auto":        "Comme d'habitude",
    "soft":        "Tout en douceur",
    "upbeat":      "Lumineux / positif",
    "intense":     "Intense",
    "melancholic": "Mélancolique",
    "epic":        "Épique",
}

DISCOVERY_LEVELS = {
    "comfort":   0.1,
    "balanced":  0.4,
    "explore":   0.65,
    "adventure": 0.9,
}

STATUSES = {
    "avoid":    "Pas pour moi",
    "normal":   "Normal",
    "deepen":   "À explorer",
    "favorite": "J'adore",
    "must":     "Indispensable",
}

# Qualificatif de nom de playlist par univers / famille dominante.
UNIVERSE_WORD = {
    "heavy": "rock", "songs": "pop", "urban": "groove", "electro": "électro",
    "cinematic": "cinématique", "roots": "roots",
}
FAMILY_WORD = {
    "metal": "métal", "hard rock": "rock", "punk": "punk", "rock": "rock",
    "chanson française": "chanson", "folk/acoustic": "folk", "indie/alternative": "indé",
    "hip-hop/rap": "rap", "r&b/soul": "soul", "funk/disco": "funk", "jazz": "jazz",
    "film score": "cinématique", "video game music": "épique", "classical": "classique",
    "ambient": "ambient", "lo-fi/chill beats": "lo-fi", "synthwave": "synthwave",
    "dance/edm": "électro", "electronic": "électro", "neoclassical/piano": "piano",
    "celtic/folk": "celtique", "world/traditional": "du monde", "reggae": "reggae",
    "blues": "blues", "pop rock": "pop rock", "pop": "pop", "latin": "latino",
}
VIBE_WORD = {
    "soft": "calme", "upbeat": "lumineux", "intense": "énergique",
    "melancholic": "mélancolique", "epic": "épique",
}


# ---------------------------------------------------------------------------
# Proximité entre familles (0..1). Sert à la cohérence d'une playlist : son
# thème est UNE famille cœur, on n'accepte que les familles assez proches.
# Non déclaré = 0.1 (éloigné).
_NEAR = {
    "rock": {"hard rock": .85, "pop rock": .75, "indie/alternative": .75, "punk": .65, "metal": .5, "blues": .4},
    "hard rock": {"metal": .75, "punk": .6, "pop rock": .45},
    "metal": {"punk": .5, "celtic/folk": .3},
    "punk": {"indie/alternative": .5, "pop rock": .45},
    "indie/alternative": {"pop rock": .65, "pop": .5, "folk/acoustic": .5, "synthwave": .4, "electronic": .35},
    "pop": {"pop rock": .65, "k-pop/j-pop": .6, "dance/edm": .5, "r&b/soul": .45, "latin": .45,
            "chanson française": .4, "synthwave": .4, "musical theatre": .35},
    "chanson française": {"folk/acoustic": .55, "world/traditional": .35, "jazz": .3},
    "folk/acoustic": {"country": .55, "celtic/folk": .55, "blues": .35},
    "country": {"blues": .4, "rock": .35},
    "latin": {"world/traditional": .45, "reggae": .35, "dance/edm": .35},
    "k-pop/j-pop": {"dance/edm": .4},
    "musical theatre": {"film score": .4, "classical": .3},
    "hip-hop/rap": {"r&b/soul": .55, "funk/disco": .4, "lo-fi/chill beats": .35, "electronic": .3},
    "r&b/soul": {"funk/disco": .6, "jazz": .4},
    "funk/disco": {"dance/edm": .45, "jazz": .4},
    "electronic": {"dance/edm": .7, "synthwave": .65, "ambient": .5, "lo-fi/chill beats": .45},
    "dance/edm": {"synthwave": .45},
    "synthwave": {"video game music": .45},
    "lo-fi/chill beats": {"jazz": .4, "ambient": .5, "neoclassical/piano": .35},
    "ambient": {"neoclassical/piano": .6, "film score": .55, "classical": .4, "video game music": .45},
    "film score": {"video game music": .8, "classical": .6, "neoclassical/piano": .55},
    "video game music": {"classical": .45, "neoclassical/piano": .45},
    "classical": {"neoclassical/piano": .7},
    "jazz": {"blues": .55},
    "reggae": {"world/traditional": .45, "hip-hop/rap": .3},
    "world/traditional": {"celtic/folk": .55, "folk/acoustic": .4},
}
_FAM_SIM = {}
for _a, _m in _NEAR.items():
    for _b, _v in _m.items():
        _FAM_SIM[(_a, _b)] = max(_v, _FAM_SIM.get((_a, _b), 0))
        _FAM_SIM[(_b, _a)] = max(_v, _FAM_SIM.get((_b, _a), 0))


def family_similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.1
    if a == b:
        return 1.0
    if a == "other" or b == "other":
        return 0.3
    return _FAM_SIM.get((a, b), 0.1)


# Contextes trop proches pour justifier deux playlists : fusionnés.
CONTEXT_MERGE = {"commute": "drive"}
# Contextes proposés dans les questions (les autres restent compris par le
# moteur, via le texte libre ou l'historique).
ASKED_CONTEXTS = ["focus", "drive", "workout", "chill", "social", "party", "morning"]

# ---------------------------------------------------------------------------
# Libellés « humains » (front + explications)
FAMILY_FR = {
    "rock": "Rock", "hard rock": "Hard rock", "metal": "Métal", "punk": "Punk",
    "indie/alternative": "Indé / alternatif", "pop": "Pop", "pop rock": "Pop rock",
    "chanson française": "Chanson française", "folk/acoustic": "Folk / acoustique", "country": "Country",
    "latin": "Latino", "k-pop/j-pop": "K-pop / J-pop", "musical theatre": "Comédie musicale",
    "hip-hop/rap": "Rap / hip-hop", "r&b/soul": "R&B / soul", "funk/disco": "Funk / disco",
    "electronic": "Électro", "dance/edm": "Dance / EDM", "synthwave": "Synthwave",
    "lo-fi/chill beats": "Lo-fi", "ambient": "Ambient", "film score": "Musique de film",
    "video game music": "Musique de jeu vidéo", "classical": "Classique", "neoclassical/piano": "Piano / néo-classique",
    "jazz": "Jazz", "blues": "Blues", "reggae": "Reggae", "world/traditional": "Musiques du monde",
    "celtic/folk": "Celtique / folk", "other": "Autre",
}
STATUS_ORDER = ["avoid", "normal", "deepen", "favorite", "must"]
STATUS_FR = dict(STATUSES)
