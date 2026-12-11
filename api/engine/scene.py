"""Scènes (5.21).

Un genre (« rap ») met Eminem, Miyagi et CORPSE dans le même sac ; une scène
non : ce sont les artistes qu'écoutent les mêmes gens, qui tournent ensemble,
qui chantent les uns avec les autres. Quand on part d'un titre, c'est elle qui
fait la cohérence d'une playlist (et fait découvrir des artistes au passage).

Trois sources, combinées en une proximité 0–1 entre deux titres :
- les artistes proches selon Deezer (`artist_related`, récupérés la nuit sur
  GitHub) : lien direct, ou voisins en commun (deux artistes qui partagent la
  moitié de leurs proches sont de la même scène même sans lien direct) ;
- les featurings de ta bibliothèque, et les pas de l'exploration nocturne ;
- le sous-genre donné par l'IA, rattaché à une scène (`subgenre_scenes`,
  regroupement fait une fois par l'IA, complété au fil des nouveaux
  sous-genres), avec ses scènes voisines.
"""
import logging

from db import fetchall, executemany
from util import jdumps, jloads, norm, now_iso

logger = logging.getLogger(__name__)


# ------------------------------------------------------------ sous-genres → scènes
_SYSTEM = """Tu es un spécialiste des scènes musicales (communautés d'artistes et de fans : qui écoute quoi, qui tourne avec qui). On te donne des sous-genres (étiquettes libres, en anglais) issus d'une bibliothèque musicale. Rattache CHAQUE sous-genre à une scène.

Une scène est plus fine qu'un genre et regroupe ce qu'un même public écoute ensemble : par exemple « trap metal / phonk / rap SoundCloud », « rap français grand public », « rap français à texte / boom bap », « rap russe », « nu metal / rap rock », « metalcore / post-hardcore », « rock alternatif radio », « indie folk intimiste », « ambient / néo-classique », « musique de film épique / trailer ». Ne fais pas une scène par sous-genre : vise des groupes cohérents (environ 25 à 60 scènes au total), mais ne mélange jamais des publics différents juste parce que le genre est le même.

Pour chaque scène : son nom (français, court, 2 à 6 mots), jusqu'à 3 scènes voisines (dont le public se recoupe nettement), et la liste exacte des sous-genres qui en font partie (recopiés à l'identique). Si des scènes existantes te sont données, réutilise leurs noms exacts quand un sous-genre y appartient."""

_SCHEMA = {
    "type": "object",
    "properties": {"scenes": {"type": "array", "items": {
        "type": "object",
        "properties": {"name": {"type": "string"}, "near": {"type": "array", "items": {"type": "string"}},
                       "subgenres": {"type": "array", "items": {"type": "string"}}},
        "required": ["name", "near", "subgenres"], "additionalProperties": False}}},
    "required": ["scenes"], "additionalProperties": False,
}


def _sub_key(s) -> str:
    return (s or "").strip().lower()


def map_subgenres(subgenres, batch=160) -> int:
    """Rattache à une scène les sous-genres qui n'en ont pas encore."""
    import config
    from services import llm
    known = {r["subgenre"] for r in fetchall("SELECT subgenre FROM subgenre_scenes")}
    todo = sorted({_sub_key(s) for s in subgenres if _sub_key(s) and _sub_key(s) not in known
                   and _sub_key(s) != "unknown"})
    done = 0
    for i in range(0, len(todo), batch):
        part = todo[i:i + batch]
        existing = sorted({r["scene"] for r in fetchall("SELECT scene FROM subgenre_scenes")})
        user = ("Scènes existantes : " + "; ".join(existing) + "\n\n" if existing else "") + \
            "Sous-genres à rattacher :\n" + "\n".join(part)
        out = llm.structured(config.MODEL_CLASSIFY, _SYSTEM, user, _SCHEMA, name="scenes")
        rows, seen = [], set()
        for sc in out.get("scenes") or []:
            for sg in sc.get("subgenres") or []:
                k = _sub_key(sg)
                if k in part and k not in seen:
                    seen.add(k)
                    rows.append((k, sc["name"].strip(), jdumps([n.strip() for n in sc.get("near") or []][:3]),
                                 now_iso()))
        executemany("""INSERT INTO subgenre_scenes (subgenre, scene, near, updated_at) VALUES (?, ?, ?, ?)
                       ON CONFLICT (subgenre) DO UPDATE SET scene = excluded.scene, near = excluded.near,
                       updated_at = excluded.updated_at""", rows)
        done += len(rows)
    return done


# ------------------------------------------------------------ index
def build_index(catalog) -> dict:
    """Index des scènes pour un catalogue (gardé dans le catalogue)."""
    if catalog.get("_scene_idx") is not None:
        return catalog["_scene_idx"]
    tracks = catalog["tracks"]
    names = {}  # artiste Spotify → nom normalisé
    for t in tracks.values():
        for aid, an in zip(t.get("artist_ids") or [], t.get("artist_names") or []):
            names[aid] = norm(an)
    by_norm = {}
    for aid, n in names.items():
        by_norm.setdefault(n, aid)

    # Proches Deezer : ensembles de noms (pour les voisins en commun) et liens
    rel = {}
    try:
        # « ai: » (avant 5.46) : artistes nommés par l'IA pour une DEMANDE
        # (« musiques bretonnes ») rangés à tort comme proches du titre de
        # départ (OOMPH! se retrouvait voisin de Matmatah) : ignorés
        # Copie en mémoire, relue seulement quand la table change (5.59)
        from engine.tablecache import related_rows
        rows = related_rows()
    except Exception:  # table pas encore créée (tests)
        rows = []
    for aid, rn, rank in rows:
        if aid in names:
            rel.setdefault(aid, {})[rn] = rank or 25
    direct = {}

    def link(a, b, w):
        if a == b or not a or not b:
            return
        if w > direct.get((a, b), 0):
            direct[(a, b)] = direct[(b, a)] = w

    for a, rs in rel.items():
        for n, rank in rs.items():
            b = by_norm.get(n)
            if b:
                link(a, b, 1.0 - 0.4 * min(1.0, (rank - 1) / 24))
    # Featurings de ta bibliothèque. Entre artistes de genres différents
    # (5.58), un lien faible : une bande originale crédite Hans Zimmer avec
    # Lady Gaga ou Dan Reynolds, ça n'en fait pas une même scène
    fam_n = {}
    for t in tracks.values():
        fam = (t.get("f") or {}).get("family")
        if fam:
            for aid in (t.get("artist_ids") or [])[:1]:
                fam_n.setdefault(aid, {}).setdefault(fam, 0)
                fam_n[aid][fam] += 1
    main = {a: max(c, key=c.get) for a, c in fam_n.items()}
    for t in tracks.values():
        ids = (t.get("artist_ids") or [])[:4]
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                fa, fb = main.get(ids[i]), main.get(ids[j])
                link(ids[i], ids[j], 0.85 if not fa or not fb or fa == fb else 0.12)
    # Pas de l'exploration nocturne (ancrage → artiste trouvé dans sa radio)
    try:
        for r in fetchall("SELECT DISTINCT anchor, artist FROM crawl_candidates WHERE status = 'added'"):
            link(by_norm.get(norm(r["anchor"])), by_norm.get(norm(r["artist"])), 0.55)
    except Exception:
        pass
    neigh = {a: set(rs) | {names[a]} for a, rs in rel.items()}

    # Sous-genres → scènes
    try:
        sc_rows = fetchall("SELECT subgenre, scene, near FROM subgenre_scenes")
    except Exception:
        sc_rows = []
    sub_scene = {r["subgenre"]: r["scene"] for r in sc_rows}
    scene_near = {}
    for r in sc_rows:
        scene_near.setdefault(r["scene"], set()).update(jloads(r["near"], []) or [])
    for s, ns in list(scene_near.items()):  # voisinage symétrique
        for n in ns:
            scene_near.setdefault(n, set()).add(s)
    for t in tracks.values():
        f = t.get("f") or {}
        t["scene"] = sub_scene.get(_sub_key(f.get("subgenre")))
    idx = {"direct": direct, "neigh": neigh, "scene_near": scene_near, "cache": {},
           "has_graph": bool(rel), "has_scenes": bool(sub_scene)}
    catalog["_scene_idx"] = idx
    return idx


def artist_sim(idx, a, b) -> float:
    if a == b:
        return 1.0
    key = (a, b) if a < b else (b, a)
    c = idx["cache"].get(key)
    if c is not None:
        return c
    s = idx["direct"].get((a, b), 0.0)
    na, nb = idx["neigh"].get(a), idx["neigh"].get(b)
    if na and nb:
        j = len(na & nb) / max(1, min(len(na), len(nb)))
        s = max(s, min(0.9, 1.8 * j))
    idx["cache"][key] = s
    return s


def track_sim(idx, t, seed) -> float:
    """Proximité de scène entre deux titres, 0–1."""
    best_a = 0.0
    for a in (t.get("artist_ids") or [])[:3]:
        for b in (seed.get("artist_ids") or [])[:3]:
            best_a = max(best_a, artist_sim(idx, a, b))
            if best_a >= 1.0:
                break
    s1, s2 = t.get("scene"), seed.get("scene")
    sub = 0.0
    if s1 and s2:
        if _sub_key((t.get("f") or {}).get("subgenre")) == _sub_key((seed.get("f") or {}).get("subgenre")):
            sub = 1.0
        elif s1 == s2:
            sub = 0.8
        elif s2 in idx["scene_near"].get(s1, ()):
            sub = 0.4
    # Les artistes priment : si l'on connaît les proches des deux côtés et
    # qu'ils ne se recoupent pas du tout, un sous-genre voisin ne suffit pas
    # (Eminem « trap rap » n'est pas de la scène de CORPSE « trap metal »)
    graph = any(a in idx["neigh"] for a in (t.get("artist_ids") or [])[:3]) and \
        any(b in idx["neigh"] for b in (seed.get("artist_ids") or [])[:3])
    k = 0.45 if graph and best_a < 0.1 and sub < 1.0 else 0.85
    # « ou » probabiliste : l'un ou l'autre suffit, les deux renforcent
    return round(1 - (1 - best_a) * (1 - k * sub), 3)


def scene_of(catalog, tids) -> dict:
    """{track_id: proximité de scène avec le plus proche des titres donnés}
    pour tout le catalogue."""
    idx = build_index(catalog)
    tracks = catalog["tracks"]
    seeds = [tracks[s] for s in tids if s in tracks]
    if not seeds:
        return {}
    return {tid: max(track_sim(idx, t, s) for s in seeds) for tid, t in tracks.items() if t.get("f")}
