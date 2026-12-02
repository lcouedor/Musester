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
    "drive":   {"label": "Route",    "desc": "Voiture"},
    "workout": {"label": "Sport",    "desc": "Sport"},
    "chill":   {"label": "Détente",  "desc": "Détente / soirée calme"},
    "social":  {"label": "Ambiance", "desc": "Invités / fond sonore"},
    "party":   {"label": "Soirée",   "desc": "Fête / ça bouge"},
    "commute": {"label": "Trajet",   "desc": "Transports / marche"},
    "morning": {"label": "Matin",    "desc": "Réveil / matinée"},
}
CONTEXT_LIST = list(CONTEXTS)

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
    "normal":   "Normal",
    "deepen":   "À approfondir",
    "favorite": "Favori",
    "must":     "Incontournable",
    "avoid":    "À éviter",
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
