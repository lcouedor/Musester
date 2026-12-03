"""Règles personnelles : stockage, compilation par l'IA, vérification.

1. À l'écriture, l'IA traduit la règle en contrainte structurée (une fois,
   mise en cache avec la règle) → le moteur l'applique sans IA.
2. Après chaque composition, l'IA relit les playlists avec les règles en
   clair et signale ce qui les enfreint encore (ce que la structure ne sait
   pas exprimer) → ces titres sont retirés et remplacés.
"""
import logging
import uuid

import config
from engine import rules as R
from engine.vocab import FAMILY_LIST, MOODS, VOCALS, CONTEXTS, BASE_CONTEXTS, FAMILY_FR
from services import llm
from util import settings_get, settings_set, now_iso

logger = logging.getLogger(__name__)


def get(user_id: str) -> dict:
    r = settings_get(user_id).get("rules") or {}
    return {"enabled": r.get("enabled", True), "items": r.get("items", [])}


def save(user_id: str, data: dict):
    settings_set(user_id, "rules", data)


def active(user_id: str) -> list:
    r = get(user_id)
    if not r["enabled"]:
        return []
    return [i for i in r["items"] if i.get("on", True)]


# ------------------------------------------------------------- compilation
_SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["exclude", "only", "prefer", "limit", "other"]},
        "contexts": {"type": "array", "items": {"type": "string", "enum": list(BASE_CONTEXTS)}},
        "families": {"type": "array", "items": {"type": "string", "enum": FAMILY_LIST}},
        "artists": {"type": "array", "items": {"type": "string"}},
        "moods": {"type": "array", "items": {"type": "string", "enum": MOODS}},
        "vocals": {"type": "array", "items": {"type": "string", "enum": VOCALS}},
        "languages": {"type": "array", "items": {"type": "string"}},
        "energy_min": {"type": "integer", "enum": [0, 1, 2, 3, 4, 5]},
        "energy_max": {"type": "integer", "enum": [0, 1, 2, 3, 4, 5]},
        "max_per_artist": {"type": "integer", "enum": [0, 1, 2, 3, 4, 5]},
        "summary": {"type": "string"},
    },
    "required": ["kind", "contexts", "families", "artists", "moods", "vocals", "languages",
                 "energy_min", "energy_max", "max_per_artist", "summary"],
    "additionalProperties": False,
}

_SYSTEM = ("Tu traduis une règle écrite en français par un utilisateur, pour son générateur de playlists "
           "quotidiennes, en contrainte structurée.\n"
           "kind: exclude = les morceaux correspondant aux critères sont interdits ; only = SEULS les morceaux "
           "correspondant sont autorisés ; prefer = bonus pour ceux qui correspondent ; limit = max_per_artist "
           "titres par artiste et par playlist ; other = la règle ne peut pas s'exprimer avec ces critères (elle "
           "sera vérifiée au cas par cas).\n"
           "Critères (ET entre critères, OU à l'intérieur ; liste vide = pas de contrainte) : families, artists "
           "(noms exacts), moods, vocals, languages (codes ISO 639-1 de la langue chantée, ex. fr, en), "
           "energy_min / energy_max sur une échelle 1 (très calme) à 5 (maximale), 0 = pas de borne.\n"
           "contexts: les playlists concernées, vide = toutes. Contextes : "
           + ", ".join(f"{k} = {v['desc']}" for k, v in BASE_CONTEXTS.items())
           + ".\nFamilles : " + ", ".join(f"{k} ({v})" for k, v in FAMILY_FR.items())
           + "\nsummary : la règle reformulée simplement en français, 12 mots max, telle que tu l'as comprise.")


def compile_rule(text: str) -> dict:
    try:
        return llm.structured(config.MODEL_LIGHT, _SYSTEM, text[:300], _SCHEMA, name="rule")
    except Exception as e:
        logger.warning("rule compile failed: %s", e)
        return {"kind": "other", "contexts": [], "families": [], "artists": [], "moods": [], "vocals": [],
                "languages": [], "energy_min": 0, "energy_max": 0, "max_per_artist": 0,
                "summary": text[:80]}


def add(user_id: str, text: str) -> dict:
    data = get(user_id)
    item = {"id": uuid.uuid4().hex[:10], "text": text.strip()[:300], "on": True,
            "created_at": now_iso(), **compile_rule(text)}
    data["items"].append(item)
    save(user_id, data)
    return item


# ------------------------------------------------------------ vérification
_V_SCHEMA = {
    "type": "object",
    "properties": {"violations": {"type": "array", "items": {
        "type": "object",
        "properties": {"playlist": {"type": "integer"}, "track": {"type": "integer"},
                       "rule": {"type": "integer"}, "why": {"type": "string"}},
        "required": ["playlist", "track", "rule", "why"], "additionalProperties": False}}},
    "required": ["violations"], "additionalProperties": False,
}

_V_SYSTEM = ("You check music playlists against the listener's personal rules (written in French). Each rule "
             "applies to every playlist unless it names a situation. Report ONLY clear violations, using your "
             "knowledge of each song (genre, language, mood, energy) plus the given data. A rule about what to "
             "include more of ('prefer', 'more of') is never violated by a single song. why: 6 words max, in French. "
             "Empty list when everything is fine.")


def verify(plans: list, rules: list, tracks: dict) -> list:
    """→ [{context, track_id, rule_id, why}] ; [] si rien à signaler ou si l'IA
    ne répond pas (on ne bloque jamais une génération là-dessus)."""
    if not rules or not plans:
        return []
    lines = ["Rules:"] + [f"R{i}. {r['text']}" for i, r in enumerate(rules)]
    for pi, p in enumerate(plans):
        if (p.get("seed") or {}).get("labels"):
            lines.append(f"\nPlaylist P{pi} — built around the listener's own pick: "
                         + ", ".join(p["seed"]["labels"])
                         + " (rules that these picks contradict do NOT apply to this playlist)")
        else:
            lines.append(f"\nPlaylist P{pi} — situation: {CONTEXTS[p['context']]['desc']}")
        for ti, tid in enumerate(p["tracks"]):
            t = tracks[tid]
            f = t.get("f") or {}
            lines.append(f"{ti}. {t['name']} — {', '.join(t['artist_names'][:2])} | {f.get('subgenre') or f.get('family')}"
                         f" | energy {f.get('energy')} | {f.get('vocals')}" + (f" | lang {t['lang']}" if t.get("lang") else ""))
    try:
        out = llm.structured(config.MODEL_CLASSIFY, _V_SYSTEM, "\n".join(lines), _V_SCHEMA, name="check")
    except Exception as e:
        logger.warning("rules verify failed: %s", e)
        return []
    res = []
    for v in out.get("violations", []):
        pi, ti, ri = v["playlist"], v["track"], v["rule"]
        if 0 <= pi < len(plans) and 0 <= ti < len(plans[pi]["tracks"]) and 0 <= ri < len(rules):
            res.append({"context": plans[pi]["context"], "track_id": plans[pi]["tracks"][ti],
                        "rule_id": rules[ri]["id"], "why": v["why"][:60]})
    return res
