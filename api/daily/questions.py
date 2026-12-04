"""Questions du jour + mode automatique.

Les DIMENSIONS sont fixes (le moteur a besoin de valeurs structurées) ; la
formulation, le choix des questions posées et les libellés changent chaque
jour (petit appel LLM, mis en cache pour la journée). Si l'IA échoue, une
banque de formulations prend le relais : l'app ne bloque jamais là-dessus.

Les réponses par défaut sont préremplies à partir des habitudes : contextes
fréquents le même jour de la semaine, dernier niveau de découverte, etc.
"""
import logging
import random
from datetime import date

import config
from db import fetchall, fetchone, execute
from engine.vocab import CONTEXTS, BASE_CONTEXTS, VIBES, DISCOVERY_LEVELS, UNIVERSES, ASKED_CONTEXTS, CONTEXT_MERGE, FAMILY_FR
from services import llm
from util import jloads, jdumps, days_since

logger = logging.getLogger(__name__)

WEEKDAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]

DIMENSIONS = {
    "contexts": {"multi": True, "options": {k: CONTEXTS[k]["desc"] for k in ASKED_CONTEXTS}},
    "vibe": {"multi": False, "options": VIBES},
    "discovery": {"multi": False, "options": {
        "comfort": "Valeurs sûres", "balanced": "Un peu des deux",
        "explore": "Envie de nouveautés", "adventure": "Surprends-moi"}},
    "universes": {"multi": True, "options": UNIVERSES},
    "energy": {"multi": False, "options": {"low": "Plutôt calme", "normal": "Normale", "high": "Pleine forme"}},
    "time": {"multi": False, "options": {"short": "Moins d'une heure", "medium": "1 à 2 h",
                                         "long": "2 à 4 h", "allday": "Toute la journée"}},
}
# Questions sans formulation IA (saisie particulière côté app)
SPECIAL = {
    "avoid": ["Un genre à éviter aujourd'hui ?", "Quelque chose que tu ne veux pas entendre ?"],
    "seed": ["Un titre ou un artiste en tête ?", "Une envie précise pour démarrer ?"],
    "sounds": ["Qu'est-ce qui te ferait envie aujourd'hui ?", "Tu as envie d'entendre quoi aujourd'hui ?",
               "Quels sons pour ta journée ?", "Tu pars de quels titres aujourd'hui ?"],
}
ENERGY_SHIFT = {"low": -1, "normal": 0, "high": 1}
TIME_FACTOR = {"short": 0.6, "medium": 1.0, "long": 1.5, "allday": 2.2}
QUESTIONS_VERSION = 5

FALLBACK = {
    "contexts": ["Qu'est-ce qui t'attend aujourd'hui ?", "Au programme de la journée ?",
                 "Tu écouteras de la musique pendant… ?", "On prépare la bande-son de quoi ?"],
    "vibe": ["Quelle humeur pour ta musique ?", "Des morceaux plutôt joyeux, sombres… ?", "Quel ton pour tes morceaux ?"],
    "discovery": ["Découvertes ou valeurs sûres ?", "On sort des sentiers battus ?",
                  "Envie de nouveauté aujourd'hui ?"],
    "universes": ["Des styles de musique qui te tentent ?", "Un style de musique en particulier ?"],
    "energy": ["Ton énergie du jour ?", "Tu te sens d'attaque ?"],
    "time": ["Combien de temps de musique aujourd'hui ?", "Tu vas écouter longtemps ?"],
}


# ----------------------------------------------------------------- habits
def habits(user_id: str, day: str) -> dict:
    """Réponses par défaut déduites des générations passées."""
    wd = date.fromisoformat(day).weekday()
    gens = fetchall("""SELECT day, answers FROM generations WHERE user_id = ? AND status = 'done'
                       ORDER BY created_at DESC LIMIT 60""", (user_id,))
    ctx_score, n_days = {}, set()
    last_disc, last_univ = None, []
    last = {}
    for g in gens:
        a = jloads(g["answers"], {})
        if g["day"] in n_days:
            continue
        n_days.add(g["day"])
        age = days_since(g["day"] + "T12:00:00Z")
        w = 0.5 ** (age / 21) * (1.0 if date.fromisoformat(g["day"]).weekday() == wd else 0.35)
        for c in a.get("contexts", []):
            c = CONTEXT_MERGE.get(c, c)
            ctx_score[c] = ctx_score.get(c, 0) + w
        if last_disc is None and a.get("discovery"):
            last_disc = a["discovery"]
        for k in ("energy", "time", "discovery_by_ctx"):
            if k not in last and a.get(k):
                last[k] = a[k]
    if ctx_score:
        top = max(ctx_score.values())
        contexts = [c for c, s in sorted(ctx_score.items(), key=lambda x: -x[1]) if s >= 0.45 * top][:3]
    else:
        contexts = ["focus", "drive"] if wd < 5 else ["chill", "drive"]
    return {"contexts": contexts, "sounds": [], "vibe": "auto", "discovery": last_disc or "balanced",
            "universes": last_univ, "energy": last.get("energy", "normal"), "time": last.get("time", "medium"),
            "discovery_by_ctx": last.get("discovery_by_ctx") or {}, "avoid": [], "seed": None,
            "_learned": bool(ctx_score)}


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

_SYSTEM = """Tu écris le mini-questionnaire quotidien d'une app perso qui prépare des playlists Spotify. Ton : complice, léger, varié, jamais niais, tutoiement, français. Pour chaque dimension demandée : une question courte (max 60 caractères) formulée différemment des jours précédents, et pour CHAQUE valeur fournie un NOUVEAU libellé court et imagé (max 22 caractères, commence par un emoji) qui ne recopie pas le libellé par défaut mais garde le même sens sans ambiguïté — garde exactement les mêmes "value". Les libellés d'une même question doivent être clairement distincts les uns des autres : deux options ne doivent jamais pouvoir se confondre (ex. ne pas écrire « Sur la route » et « En chemin »). Clarté avant tout : la question doit dire littéralement ce qu'elle demande, compréhensible sans réfléchir — aucune métaphore ni image dans la question (jamais « couleur », « teinte », « saveur », « mix », « carte blanche »…). Le sens de chaque dimension : contexts = ce que tu vas faire en écoutant ; vibe = l'humeur des morceaux (doux, joyeux, intense, mélancolique, épique) ; energy = ton niveau d'énergie à toi ; time = combien de temps tu écouteras ; discovery = titres connus ou nouveaux ; universes = styles de musique préférés. Les libellés restent explicites (l'emoji en plus, pas à la place du sens). Tu peux t'inspirer du jour, de la saison et du moment de la journée. Une phrase d'accueil courte (max 70 caractères)."""


def _season(d: date) -> str:
    return ["hiver", "hiver", "printemps", "printemps", "printemps", "été", "été", "été",
            "automne", "automne", "automne", "hiver"][d.month - 1]


def build_questions(user_id: str, day: str, hour: int = 9) -> dict:
    row = fetchone("SELECT data FROM daily_questions WHERE user_id = ? AND day = ?", (user_id, day))
    defaults = habits(user_id, day)
    if row:
        data = jloads(row["data"])
        if data.get("v") == QUESTIONS_VERSION:
            data["defaults"] = defaults
            data["families"] = _families(user_id)
            data["suggestions"] = _suggestions(user_id, day)
            return data

    rng = random.Random(f"{user_id}-{day}")
    d = date.fromisoformat(day)
    # Une petite minute : tout est prérempli d'après tes habitudes, on peut
    # enchaîner « Suivant ». Pas d'« humeur » ni de « moment » à choisir dans
    # une liste (trop dur à dire d'avance, et une activité dit mal quel son
    # on veut) : on part de titres (5.15), le reste se dit en texte libre.
    asked = ["energy", "time", "discovery"]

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
    data["suggestions"] = _suggestions(user_id, day)
    return data


def _suggestions(user_id: str, day: str) -> list:
    from daily.seeds import suggest
    try:
        return suggest(user_id, day)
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
        opts = [{"value": v, "label": labels.get(v, l)} for v, l in valid.items()]
        qs.append({"dimension": k, "text": q["text"][:80], "multi": DIMENSIONS[k]["multi"], "options": opts})
    return qs


# --------------------------------------------------------------- free text
_FT_SCHEMA = {
    "type": "object",
    "properties": {
        "add_contexts": {"type": "array", "items": {"type": "string", "enum": list(BASE_CONTEXTS)}},
        "remove_contexts": {"type": "array", "items": {"type": "string", "enum": list(BASE_CONTEXTS)}},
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
        "texture": {"type": "string", "enum": ["any", "ambient"]},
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
    "required": ["add_contexts", "remove_contexts", "vibe", "discovery", "prefer_universes",
                 "avoid_universes", "energy_shift", "durations", "vocals", "calm", "prefer_families",
                 "avoid_families", "popularity", "texture", "moments", "summary"],
    "additionalProperties": False,
}

_FT_SYSTEM = """Traduis la demande libre d'un utilisateur (en français) en ajustements structurés pour un générateur de playlists. Contextes: """ + \
    ", ".join(f"{k}={v['desc']}" for k, v in BASE_CONTEXTS.items()) + \
    ". Univers: " + ", ".join(f"{k}={v}" for k, v in UNIVERSES.items()) + \
    """. vibe='auto' si rien n'est dit sur l'ambiance. vocals : 'instrumental' si la musique doit rester sans paroles (concentration, lecture…), 'fewer' si peu de chant gênerait moins (en fond pendant une partie, une discussion…), 'vocal' si on veut chanter, 'any' sinon. calm : true seulement si le moment demande une musique douce et sans agressivité (s'endormir, lire, dîner calme…). energy_shift : -1 si le moment appelle plus calme, +1 si plus d'énergie, 0 sinon. moments : seulement si la demande décrit PLUSIEURS moments d'écoute distincts dans la journée (ex. « focus la journée et sport le soir » → 2 éléments) ; un élément par moment, avec label (2 à 4 mots, français, ex. « Sport du soir »), context (situation la plus proche), ses propres energy_shift / vocals / calm, minutes (0 si non précisé). Liste vide s'il n'y a qu'un moment ou aucun : les champs globaux suffisent alors. prefer_families / avoid_families : genres précis demandés ou refusés (« rock doux » → rock, pop rock), vides sinon. popularity : 'underground' si on demande des artistes peu connus / confidentiels / pas mainstream, 'known' si on veut des titres connus / des classiques, 'any' sinon. texture : 'ambient' si on demande une musique d'ambiance, planante, atmosphérique, en nappes, pour le fond, 'any' sinon. N'invente rien qui n'est pas demandé. durations seulement si une durée est explicitement mentionnée. summary: reformulation en 8 mots max."""


def interpret_free_text(text: str) -> dict:
    try:
        return llm.structured(config.MODEL_LIGHT, _FT_SYSTEM, text[:500], _FT_SCHEMA, name="adjust")
    except Exception as e:
        logger.warning("free text interpretation failed: %s", e)
        return {}
