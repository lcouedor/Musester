"""Noms des playlists (5.25).

Le nom automatique (« famille + moment deviné ») tombait presque toujours sur
« … pour la route » et ignorait ce que tu avais écrit. Désormais l'IA nomme
chaque playlist d'après ce qu'elle CONTIENT (sous-genres, humeurs, énergie,
quelques artistes) et ce que tu as demandé (ton message, ton texte du matin),
et choisit le moment d'écoute seulement s'il est clair. Un seul appel pour
toutes les playlists d'une génération ; en cas d'échec, le nom automatique
reste.
"""
import logging
from collections import Counter

import config
from engine.compose import MOMENT_PHRASE
from services import llm

logger = logging.getLogger(__name__)

_SYSTEM = """Tu nommes des playlists Spotify pour un fan de musique exigeant. Pour chaque playlist, on te donne son point de départ, ce que la personne a demandé (s'il y a quelque chose), et son contenu réel : sous-genres, humeurs, énergie (1 calme à 5 intense), part de titres chantés, quelques artistes.

Nom : en français, 2 à 4 mots, évocateur et précis, qui dit le son ET l'humeur, avec un seul adjectif ou une seule image (pas « sombre et rageur », pas d'énumération) (ex. « Metalcore à vif », « Rap à texte, nuit noire », « Nappes cinématiques », « Indie mélancolique », « Trap metal saturé »). Les noms de genre anglais courants sont permis (metalcore, trap, post-rock). Pas de nom d'artiste ni de titre, pas d'émoji, pas de guillemets, pas de mot générique seul (« Mix », « Playlist », « Sélection »). Évite « pour la route » sauf si on parle vraiment de conduire. Si la personne a demandé quelque chose (« rock doux », « en fond pour travailler »), le nom le reflète. Les noms d'une même série doivent être différents.

moment : le moment d'écoute, seulement s'il est évident d'après la demande ou le contenu, sinon "none". focus = travailler ou lire, drive = conduire, workout = sport, chill = se poser, social = fond sonore avec du monde, party = faire la fête, morning = démarrer la journée."""

_SCHEMA = {
    "type": "object",
    "properties": {"playlists": {"type": "array", "items": {
        "type": "object",
        "properties": {"index": {"type": "integer"}, "name": {"type": "string"},
                       "moment": {"type": "string", "enum": list(MOMENT_PHRASE) + ["none"]}},
        "required": ["index", "name", "moment"], "additionalProperties": False}}},
    "required": ["playlists"], "additionalProperties": False,
}


def _describe(i: int, plan: dict, tracks: dict, request: str) -> str:
    ids = [t for t in plan["tracks"] if (tracks.get(t) or {}).get("f")]
    fs = [tracks[t]["f"] for t in ids]
    if not fs:
        return ""
    subs = Counter(f.get("subgenre") for f in fs if f.get("subgenre") and f.get("subgenre") != "unknown")
    moods = Counter(m for f in fs for m in f.get("moods") or [])
    energy = sum(f.get("energy") or 3 for f in fs) / len(fs)
    sung = sum(1 for f in fs if f.get("vocals") not in ("instrumental",)) / len(fs)
    artists = list(dict.fromkeys((tracks[t].get("artist_names") or ["?"])[0] for t in ids))[:8]
    seed = plan.get("seed") or {}
    labels = seed.get("labels") or [seed.get("label") or ""]
    asked = " / ".join(x for x in ((seed.get("note") or "").strip(), (request or "").strip()) if x)
    return (f"Playlist {i}\n- départ : {', '.join(labels)}\n"
            + (f"- demandé : {asked}\n" if asked else "")
            + f"- sous-genres : {', '.join(f'{s} {round(100 * n / len(fs))} %' for s, n in subs.most_common(4))}\n"
            f"- humeurs : {', '.join(m for m, _ in moods.most_common(5))}\n"
            f"- énergie moyenne : {energy:.1f} ; titres chantés : {round(100 * sung)} %\n"
            f"- artistes : {', '.join(artists)}\n")


def name_plans(plans: list, tracks: dict, request: str = "") -> None:
    """Renomme sur place les playlists (label, moments) ; garde le nom
    automatique si l'IA échoue ou rend un nom vide."""
    todo = [(i, p) for i, p in enumerate(plans) if p.get("tracks") and p.get("seed")]
    if not todo:
        return
    user = "\n".join(_describe(i, p, tracks, request) for i, p in todo)
    try:
        out = llm.structured(config.MODEL_LIGHT, _SYSTEM, user, _SCHEMA, name="playlist_names")
    except Exception as e:
        logger.warning("naming failed: %s", e)
        return
    seen = set()
    for o in out.get("playlists") or []:
        i = o.get("index")
        if not isinstance(i, int) or not 0 <= i < len(plans):
            continue
        name = " ".join((o.get("name") or "").replace("«", "").replace("»", "").replace('"', "").split())[:60]
        if len(name) < 3 or name.lower() in seen:
            continue
        seen.add(name.lower())
        plans[i]["label"] = name[:1].upper() + name[1:]
        m = o.get("moment")
        plans[i]["moments"] = [m] if m in MOMENT_PHRASE else []
