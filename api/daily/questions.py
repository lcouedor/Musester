"""Questions du jour + mode automatique.

Les DIMENSIONS sont fixes (le moteur a besoin de valeurs structurées) ; la
formulation, le choix des questions posées et les libellés changent chaque
jour (petit appel LLM, mis en cache pour la journée). Si l'IA échoue, une
banque de formulations prend le relais : l'app ne bloque jamais là-dessus.

Les réponses par défaut sont préremplies à partir des habitudes : dernier
niveau de découverte, d'énergie, de durée.
"""
import logging
import re
import random
from datetime import date

import config
from db import fetchall, fetchone, execute
from engine.vocab import BASE_CONTEXTS, VIBES, DISCOVERY_LEVELS, UNIVERSES, FAMILY_FR, MOODS
from services import llm
from util import jloads, jdumps

logger = logging.getLogger(__name__)

WEEKDAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]

DIMENSIONS = {
    "discovery": {"multi": False, "options": {
        "comfort": "Mes titres", "balanced": "Quelques découvertes",
        "explore": "Moitié découvertes", "adventure": "Surtout des découvertes"}},
    # Des durées visées, pas des fourchettes (5.58)
    "time": {"multi": False, "options": {"short": "45 min", "medium": "1 h 30", "two": "2 h",
                                         "long": "3 h", "allday": "4 h"}},
}
# Questions sans formulation IA (saisie particulière côté app)
SPECIAL = {
    "avoid": ["Un genre à éviter aujourd'hui ?", "Quelque chose que tu ne veux pas entendre ?"],
    "sounds": ["Qu'est-ce qui te ferait envie aujourd'hui ?", "Tu as envie d'entendre quoi aujourd'hui ?",
               "Quels sons pour ta journée ?", "Tu pars de quels titres aujourd'hui ?"],
}
ENERGY_SHIFT = {"low": -1, "normal": 0, "high": 1}
# Durée visée par playlist selon la réponse du matin (5.58 : une durée, plus
# une fourchette ; avant 5.57, un facteur sur 80 min donnait 2 h pour « 2 à 4 h »)
TIME_MINUTES = {"short": 45, "medium": 90, "two": 120, "long": 180, "allday": 240}
QUESTIONS_VERSION = 7

FALLBACK = {
    "discovery": ["Découvertes ou valeurs sûres ?", "On sort des sentiers battus ?",
                  "Envie de nouveauté aujourd'hui ?"],
    "time": ["Combien de temps de musique aujourd'hui ?", "Tu vas écouter longtemps ?"],
}


# ----------------------------------------------------------------- habits
def habits(user_id: str, day: str) -> dict:
    """Réponses par défaut : les dernières données (énergie, durée, découverte)."""
    last = {}
    for g in fetchall("""SELECT answers FROM generations WHERE user_id = ? AND status = 'done'
                         ORDER BY created_at DESC LIMIT 30""", (user_id,)):
        a = jloads(g["answers"], {})
        for k in ("discovery", "time"):
            if k not in last and a.get(k):
                last[k] = a[k]
    return {"sounds": [], "discovery": last.get("discovery", "balanced"),
            "time": last.get("time", "medium"), "avoid": []}


# ---------------------------------------------------------------- phrasing
_SCHEMA = {
    "type": "object",
    "properties": {
        "greeting": {"type": "string"},
        "questions": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "dimension": {"type": "string", "enum": list(DIMENSIONS)},
                "text": {"type": "string"},
                "options": {"type": "array", "items": {
                    "type": "object",
                    "properties": {"value": {"type": "string"}, "label": {"type": "string"}},
                    "required": ["value", "label"], "additionalProperties": False}},
            },
            "required": ["dimension", "text", "options"], "additionalProperties": False}},
    },
    "required": ["greeting", "questions"], "additionalProperties": False,
}

_SYSTEM = """Tu écris le mini-questionnaire quotidien d'une app perso qui prépare des playlists Spotify. Ton : complice, léger, varié, jamais niais, tutoiement, français. Pour chaque dimension demandée : une question courte (max 60 caractères) formulée différemment des jours précédents, et pour CHAQUE valeur fournie un NOUVEAU libellé court et imagé (max 22 caractères, commence par un emoji) qui ne recopie pas le libellé par défaut mais garde le même sens sans ambiguïté — garde exactement les mêmes "value". Les libellés d'une même question doivent être clairement distincts les uns des autres : deux options ne doivent jamais pouvoir se confondre (ex. ne pas écrire « Sur la route » et « En chemin »). Clarté avant tout : la question doit dire littéralement ce qu'elle demande, compréhensible sans réfléchir — aucune métaphore ni image dans la question (jamais « couleur », « teinte », « saveur », « mix », « carte blanche »…). Le sens de chaque dimension : time = combien de temps tu écouteras ; discovery = titres connus ou nouveaux. Les libellés restent explicites (l'emoji en plus, pas à la place du sens). Tu peux t'inspirer du jour, de la saison et du moment de la journée. Une phrase d'accueil courte (max 70 caractères)."""


def _season(d: date) -> str:
    return ["hiver", "hiver", "printemps", "printemps", "printemps", "été", "été", "été",
            "automne", "automne", "automne", "hiver"][d.month - 1]


def build_questions(user_id: str, day: str, hour: int = 9, with_suggestions: bool = True) -> dict:
    row = fetchone("SELECT data FROM daily_questions WHERE user_id = ? AND day = ?", (user_id, day))
    defaults = habits(user_id, day)
    if row:
        data = jloads(row["data"])
        if data.get("v") == QUESTIONS_VERSION:
            data["defaults"] = defaults
            data["families"] = _families(user_id)
            data["suggestions"] = _suggestions(user_id, day) if with_suggestions else None
            return data

    rng = random.Random(f"{user_id}-{day}")
    d = date.fromisoformat(day)
    # Une petite minute : tout est prérempli d'après tes habitudes, on peut
    # enchaîner « Suivant ». Pas d'« humeur » ni de « moment » à choisir dans
    # une liste (trop dur à dire d'avance, et une activité dit mal quel son
    # on veut) : on part de titres (5.15), le reste se dit en texte libre.
    # Plus de question d'énergie (5.58) : une playlist partie d'un titre est
    # à son image ; « plus calme » se dit en mots si on y tient
    asked = ["time", "discovery"]

    questions = None
    try:
        dims = "\n".join(f"- {k}: " + ", ".join(f"{v}={lbl}" for v, lbl in DIMENSIONS[k]["options"].items())
                         for k in asked)
        moment = "matin" if hour < 12 else "après-midi" if hour < 18 else "soir"
        user = (f"Nous sommes {WEEKDAYS[d.weekday()]} {d.day}/{d.month}, {_season(d)}, le {moment}.\n"
                f"Dimensions à demander, dans cet ordre (value=libellé par défaut) :\n{dims}")
        out = llm.structured(config.MODEL_LIGHT, _SYSTEM, user, _SCHEMA, name="questions", effort="none")
        questions = _validate(out, asked)
        greeting = out.get("greeting", "")[:90]
    except Exception as e:
        logger.warning("Question phrasing failed, fallback: %s", e)
    if not questions:
        greeting = f"Bon {WEEKDAYS[d.weekday()]} !"
        questions = [{"dimension": k, "text": rng.choice(FALLBACK[k]), "multi": DIMENSIONS[k]["multi"],
                      "options": [{"value": v, "label": l} for v, l in DIMENSIONS[k]["options"].items()]}
                     for k in asked]
    questions = [{"dimension": "sounds", "text": rng.choice(SPECIAL["sounds"]), "special": True}] + questions
    questions += [{"dimension": "avoid", "text": rng.choice(SPECIAL["avoid"]), "special": True}]
    data = {"day": day, "greeting": greeting, "questions": questions, "v": QUESTIONS_VERSION}
    execute("""INSERT INTO daily_questions (user_id, day, data) VALUES (?, ?, ?)
               ON CONFLICT (user_id, day) DO UPDATE SET data = excluded.data""", (user_id, day, jdumps(data)))
    data["defaults"] = defaults
    data["families"] = _families(user_id)
    data["suggestions"] = _suggestions(user_id, day) if with_suggestions else None
    return data


def first_suggestions(user_id: str, day: str) -> list:
    return _suggestions(user_id, day)


def _suggestions(user_id: str, day: str) -> list:
    from daily.seeds import suggest, remember_shown
    try:
        out = suggest(user_id, day)
        # Le premier jeu montré ce jour-là est celui qu'on retient (5.35)
        remember_shown(user_id, day, [x["id"] for x in out])
        return out
    except Exception as e:
        logger.warning("seed suggestions failed: %s", e)
        return []


def _families(user_id: str, n: int = 12) -> list:
    """Genres les plus présents dans tes likes (choix de « à éviter »)."""
    cnt = {}
    for r in fetchall("""SELECT a.data FROM library l JOIN track_ai a ON a.track_id = l.track_id
                         WHERE l.user_id = ? AND l.removed_at IS NULL""", (user_id,)):
        fam = (jloads(r["data"], {}) or {}).get("family")
        if fam and fam in FAMILY_FR and fam != "other":
            cnt[fam] = cnt.get(fam, 0) + 1
    return [{"value": f, "label": FAMILY_FR[f]} for f in sorted(cnt, key=lambda f: -cnt[f])[:n]]


def _validate(out: dict, asked: list):
    qs = []
    by_dim = {q["dimension"]: q for q in out.get("questions", [])}
    for k in asked:
        q = by_dim.get(k)
        if not q:
            return None
        valid = DIMENSIONS[k]["options"]
        labels = {o["value"]: o["label"][:28] for o in q["options"] if o["value"] in valid}
        if k == "time":
            labels = {}  # une durée se lit telle quelle : pas de libellé réinventé
        opts = [{"value": v, "label": labels.get(v, l)} for v, l in valid.items()]
        qs.append({"dimension": k, "text": q["text"][:80], "multi": DIMENSIONS[k]["multi"], "options": opts})
    return qs


# --------------------------------------------------------------- free text
_FT_SCHEMA = {
    "type": "object",
    "properties": {
        "vibe": {"type": "string", "enum": list(VIBES)},
        "discovery": {"type": "string", "enum": ["unchanged"] + list(DISCOVERY_LEVELS)},
        "prefer_universes": {"type": "array", "items": {"type": "string", "enum": list(UNIVERSES)}},
        "avoid_universes": {"type": "array", "items": {"type": "string", "enum": list(UNIVERSES)}},
        "energy_shift": {"type": "integer", "enum": [-1, 0, 1]},
        "durations": {"type": "array", "items": {
            "type": "object",
            "properties": {"context": {"type": "string", "enum": list(BASE_CONTEXTS)},
                           "minutes": {"type": "integer"}},
            "required": ["context", "minutes"], "additionalProperties": False}},
        "vocals": {"type": "string", "enum": ["any", "fewer", "instrumental", "vocal"]},
        "calm": {"type": "boolean"},
        "prefer_families": {"type": "array", "items": {"type": "string", "enum": list(FAMILY_FR)}},
        "avoid_families": {"type": "array", "items": {"type": "string", "enum": list(FAMILY_FR)}},
        "popularity": {"type": "string", "enum": ["any", "underground", "known"]},
        "energy_min": {"type": "integer", "enum": [0, 1, 2, 3, 4, 5]},
        "energy_max": {"type": "integer", "enum": [0, 1, 2, 3, 4, 5]},
        "era_from": {"type": "integer"},
        "era_to": {"type": "integer"},
        "languages": {"type": "array", "items": {"type": "string", "enum": ["fr", "en", "es", "de", "it", "pt", "ja", "ko", "ru", "ar", "other"]}},
        "genre_free": {"type": "boolean"},
        "theme": {"type": "string"},
        "theme_tracks": {"type": "array", "items": {
            "type": "object", "properties": {"artist": {"type": "string"}, "title": {"type": "string"}},
            "required": ["artist", "title"], "additionalProperties": False}},
        "moods": {"type": "array", "items": {"type": "string", "enum": MOODS}},
        "dance": {"type": "boolean"},
        "moments": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "label": {"type": "string"},
                "context": {"type": "string", "enum": list(BASE_CONTEXTS)},
                "energy_shift": {"type": "integer", "enum": [-1, 0, 1]},
                "vocals": {"type": "string", "enum": ["any", "fewer", "instrumental", "vocal"]},
                "calm": {"type": "boolean"},
                "minutes": {"type": "integer"},
            },
            "required": ["label", "context", "energy_shift", "vocals", "calm", "minutes"],
            "additionalProperties": False}},
        "summary": {"type": "string"},
    },
    "required": ["vibe", "discovery", "prefer_universes",
                 "avoid_universes", "energy_shift", "durations", "vocals", "calm", "prefer_families",
                 "avoid_families", "popularity", "moods", "dance", "energy_min", "energy_max", "era_from", "era_to",
                 "languages", "genre_free", "theme", "theme_tracks", "moments", "summary"],
    "additionalProperties": False,
}

_FT_SYSTEM = """Traduis la demande libre d'un utilisateur (en français) en ajustements structurés pour un générateur de playlists. Contextes: """ + \
    ", ".join(f"{k}={v['desc']}" for k, v in BASE_CONTEXTS.items()) + \
    ". Univers: " + ", ".join(f"{k}={v}" for k, v in UNIVERSES.items()) + \
    """. vibe='auto' si rien n'est dit sur l'ambiance. vocals : 'instrumental' si la musique doit rester sans paroles (concentration, lecture…), 'fewer' si peu de chant gênerait moins (en fond pendant une partie, une discussion…), 'vocal' si on veut chanter, 'any' sinon. calm : true seulement si le moment demande une musique douce et sans agressivité (s'endormir, lire, dîner calme…). energy_shift : -1 si le moment appelle plus calme, +1 si plus d'énergie, 0 sinon ; « planant », « aérien », « rêveur » décrivent une texture, pas un cran plus calme : energy_shift 0, energy_max 3. moments : seulement si la demande décrit PLUSIEURS moments d'écoute distincts dans la journée (ex. « focus la journée et sport le soir » → 2 éléments) ; un élément par moment, avec label (2 à 4 mots, français, ex. « Sport du soir »), context (situation la plus proche), ses propres energy_shift / vocals / calm, minutes (0 si non précisé). Liste vide s'il n'y a qu'un moment ou aucun : les champs globaux suffisent alors. prefer_families / avoid_families : genres précis demandés ou refusés (« rock doux » → rock, pop rock), vides sinon. popularity : 'underground' si on demande des artistes peu connus / confidentiels / pas mainstream, 'known' si on veut des titres connus / des classiques, 'any' sinon. moods : 0 à 3 humeurs demandées (« mélancolique », « soirée pluvieuse » → melancholic, introspective), vide si aucune. dance : true seulement si on veut danser ou faire danser. energy_min / energy_max : bornes d'énergie absolues de 1 (très calme, ambient) à 5 (maximale), 0 si aucune borne n'est vraiment demandée ; ne mets 1 ou 2 que pour une demande très calme (« pour s'endormir », « méditation » → energy_max 2) ; une ambiance douce, fluide ou sans agressivité → energy_max 3 au plus bas ; « pour le sport à fond » → energy_min 4. era_from / era_to : années demandées (« années 80 » → 1980 / 1989), 0 sinon. languages : langues de chant demandées, vide sinon. genre_free : true si ce qui est demandé prime sur le genre du titre de départ (« Noël », « peu importe le style », une ambiance plus importante que le genre) et qu'on peut aller vers d'autres genres, false sinon. theme : sujet, occasion ou univers demandé que les autres champs ne disent pas (« Noël », « faire le sapin », « road trip », « cuisine italienne », « Halloween »), en 1 à 4 mots ; vide si la demande se dit entièrement avec les autres champs (une humeur, un genre, une énergie). theme_tracks : seulement si theme n'est pas vide, 15 à 20 vrais titres (artiste, titre officiel exact) qui collent au thème ET gardent l'esprit du reste de la demande (genres, énergie, époque), variés, pas que des évidences ; vide sinon. N'invente rien qui n'est pas demandé. durations seulement si une durée est explicitement mentionnée. summary: reformulation en 8 mots max."""


_KW = {
    "calm": r"\b(doux|douce|calmes?|tranquilles?|apais\w*|pos[ée]e?s?|relax\w*|s'endormir|dormir|zen|chill)\b",
    # « Planant » (5.36) : un cas comme un autre, dit avec les critères
    # généraux (énergie basse, peu de chant, humeur rêveuse, style libre)
    "ambient": r"\b(planant\w*|ambiant\w*|d'ambiance|atmosph[ée]riques?|nappes?|en fond|fond sonore|aérien\w*)\b",
    "instrumental": r"(sans (aucune? )?(paroles?|voix|chant|chanteur\w*)|pas de (paroles?|voix|chant)|aucune? (paroles?|voix|chant)|"
                    r"instrumenta\w*|zéro (paroles?|voix|chant))",
    "fewer": r"(peu de (chant|voix|paroles?)|voix discrètes?|pas trop de (chant|voix|paroles?)|un peu de (chant|voix))",
    "vocal": r"(\bchant[ée]e?s?\b|avec (des )?(paroles?|voix)|à texte|à chanter|paroles qui)",
    "energy": r"\b(énergiques?|énergie|p[êe]chus?|intenses?|patate|qui bouge|ça bouge|nerveu\w*|bourrin\w*|à fond|qui envoie)\b",
    "dance": r"\b(dans(e|er|ant|ante|ants|antes|able)|danse|dancefloor|club|faire danser|bouger)\b",
    "underground": r"(underground|(pas|peu) (trop |très |si )?connus?|confidentiel\w*|pas mainstream|méconnus?|obscurs?|pépites?)",
    "known": r"\b(connus|classiques|tubes|hits|mainstream|incontournables)\b",
}
# Humeurs dites en mots → humeurs des fiches (5.34) : « mélancolique »,
# « soirée pluvieuse »… choisissent vraiment des titres de cette humeur
_MOOD_KW = [
    (r"\b(mélancoli\w*|triste\w*|tristesse|spleen|cafard|pluvieu\w*|pluie|grisaille|automne)\b",
     ["melancholic", "introspective", "nostalgic"]),
    (r"\b(nostalgi\w*|souvenirs?)\b", ["nostalgic", "melancholic"]),
    (r"\b(rêveu\w*|rêve\w*|onirique\w*|cotonneu\w*)\b", ["dreamy", "peaceful"]),
    (r"\b(sombres?|noirs?|dark|glauques?|inquiétant\w*)\b", ["dark", "tense", "mysterious"]),
    (r"\b(joyeu\w*|heureu\w*|positi\w*|ensoleill\w*|soleil|été|lumineu\w*|feel ?good|bonne humeur)\b",
     ["uplifting", "playful", "warm"]),
    (r"\b(épiques?|grandioses?|puissant\w*|héroïques?)\b", ["epic", "triumphant"]),
    (r"\b(romanti\w*|amoureu\w*|love|tendres?|câlin\w*)\b", ["romantic", "warm"]),
    (r"\b(fête|festi\w*|party|apéro)\b", ["festive", "euphoric", "groovy"]),
    (r"\b(groov\w*|funky|funk)\b", ["groovy"]),
    (r"\b(rageu\w*|colère|vénère|énervé\w*|agressi\w*)\b", ["aggressive"]),
    (r"\b(introspecti\w*|pensi\w*|réfléchi\w*|contemplati\w*)\b", ["introspective", "dreamy"]),
]
# Négation : « pas », « rien de », « pas trop », « pas du tout », « pas d' »…
# mais pas « sans paroles et calme » (seuls de petits mots entre les deux)
_NEG = re.compile(r"\b(pas|rien|jamais|sans|aucun\w*|ni|peu)\b(\s*\b(trop|très|si|du|de|des|d'|tout|vraiment|assez|beaucoup)\b'?){0,2}\s*(d')?$")


def _find(rx: str, t: str) -> tuple:
    """→ (dit, nié) : « calme » / « pas calme du tout », « rien de doux »,
    « pas trop doux ». « Rien que du doux » n'est pas une négation."""
    pos = neg = False
    for m in re.finditer(rx, t):
        before = t[max(0, m.start() - 25):m.start()]
        if _NEG.search(before) and not re.search(r"\b(pas|rien)\s+(que|qu')", before):
            neg = True
        else:
            pos = True
    return pos, neg


def _hit(rx: str, t: str) -> bool:
    return _find(rx, t)[0]


def _keywords(text: str, out: dict) -> dict:
    """Les mots clés d'un message valent toujours la même chose, quoi qu'en
    pense l'IA (5.25) : « doux » = calme, « planant » = ambiance, « sans
    paroles » seulement si c'est écrit. Une négation inverse le sens (5.34) :
    « pas calme du tout » = de l'énergie, « rock pas trop doux » = ni doux ni
    bourrin. Pour la playlist (ou la journée) concernée uniquement, jamais une
    règle permanente."""
    t = (text or "").lower().replace("’", "'")
    out = dict(out or {})
    # Les expressions de voix contiennent déjà leur négation (« pas de paroles »)
    has = {k: bool(re.search(rx, t)) for k, rx in _KW.items() if k in ("instrumental", "fewer", "vocal", "underground")}
    calm, calm_neg = _find(_KW["calm"], t)
    energy, energy_neg = _find(_KW["energy"], t)
    has["ambient"], has["dance"], has["known"] = _hit(_KW["ambient"], t), _hit(_KW["dance"], t), _hit(_KW["known"], t)
    if calm:
        out["calm"], out["energy_shift"] = True, -1
    elif energy:
        out["calm"], out["energy_shift"] = False, 1
    elif calm_neg:
        # « pas calme » = de l'énergie ; « pas trop doux » = juste pas mou
        out["calm"] = False
        out["energy_shift"] = 0 if re.search(r"pas (trop|très|si)\b", t) else 1
    elif energy_neg:
        # « pas d'énergie » = plus calme ; « pas trop intense » = juste pas à fond
        out["calm"] = False
        out["energy_shift"] = 0 if re.search(r"pas (trop|très|si)\b", t) else -1
    if has["ambient"]:
        out["energy_max"] = min(out.get("energy_max") or 3, 3)
        out["moods"] = list(dict.fromkeys(list(out.get("moods") or []) + ["dreamy", "peaceful"]))
        out["genre_free"] = True
    if has["instrumental"]:
        out["vocals"] = "instrumental"
    elif has["fewer"]:
        out["vocals"] = "fewer"
    elif has["vocal"]:
        out["vocals"] = "vocal"
    elif out.get("vocals") == "instrumental":
        # Pas écrit : un peu de chant ne gêne pas (« en fond pour bosser »)
        out["vocals"] = "fewer"
    elif has["ambient"] and out.get("vocals") in (None, "any"):
        out["vocals"] = "fewer"
    if has["dance"]:
        out["dance"] = True
    moods = list(out.get("moods") or [])
    for rx, ms in _MOOD_KW:
        if _hit(rx, t):
            moods += ms
    if moods:
        out["moods"] = list(dict.fromkeys(m for m in moods if m in MOODS))[:4]
    if has["underground"] and "pas underground" not in t:
        out["popularity"] = "underground"
    elif has["known"]:
        out["popularity"] = "known"
    return out


_FT_CACHE = {}


def interpret_free_text(text: str) -> dict:
    # Même message lu deux fois dans une création (recherche puis
    # composition) : un seul appel
    key = (text or "")[:500]
    if key in _FT_CACHE:
        return dict(_FT_CACHE[key])
    try:
        out = llm.structured(config.MODEL_LIGHT, _FT_SYSTEM, key, _FT_SCHEMA, name="adjust")
    except Exception as e:
        logger.warning("free text interpretation failed: %s", e)
        return _keywords(text, {})
    out = _keywords(text, out)
    if len(_FT_CACHE) > 200:
        _FT_CACHE.clear()
    _FT_CACHE[key] = out
    return dict(out)


_SCOPE_SYSTEM = """On prépare plusieurs playlists pour la journée, chacune construite autour d'un ou plusieurs titres de départ. La personne a écrit une demande libre. Dis à quelles playlists cette demande se rapporte.

- Une demande qui nomme un style, un artiste, une région, un thème ou un univers qui correspond à certaines playlists seulement (« des musiques bretonnes type Matmatah » quand une playlist part de Matmatah et une autre de Hans Zimmer) ne vaut que pour celles-là.
- Une demande générale sur la journée (énergie, durée, découverte, « plus calme aujourd'hui », « underground », « pour bosser ») vaut pour toutes.
- Dans le doute, toutes."""

_SCOPE_SCHEMA = {
    "type": "object",
    "properties": {"all": {"type": "boolean"}, "playlists": {"type": "array", "items": {"type": "integer"}}},
    "required": ["all", "playlists"], "additionalProperties": False,
}


def scope_free_text(text: str, playlists: list) -> list:
    """playlists : [description] → indices des playlists visées par la
    demande (toutes si elle vaut pour la journée ou si l'IA échoue)."""
    every = list(range(len(playlists)))
    if len(playlists) < 2 or not (text or "").strip():
        return every
    user = f"Demande : {text.strip()[:500]}\n\nPlaylists :\n" + "\n".join(
        f"{i}. {d}" for i, d in enumerate(playlists))
    try:
        out = llm.structured(config.MODEL_LIGHT, _SCOPE_SYSTEM, user, _SCOPE_SCHEMA, name="scope")
    except Exception as e:
        logger.warning("free text scope failed: %s", e)
        return every
    picked = sorted({i for i in out.get("playlists") or [] if isinstance(i, int) and 0 <= i < len(playlists)})
    return every if out.get("all") or not picked else picked
