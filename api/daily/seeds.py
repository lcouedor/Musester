"""Titres proposés le matin comme points de départ (5.15).

Le moment d'écoute (« travail », « fond sonore »…) disait mal quel son tu
voulais : chacun met une musique différente sur une même activité. On part
donc d'un titre, comme la radio : chaque titre coché donne une playlist
construite autour de son son.

Les propositions : des titres que tu écoutes ou aimes en ce moment (likes
récents, écoutes de ces deux semaines, vagues, favoris), assez différents
les uns des autres pour couvrir tes envies possibles (sons éloignés, genres
distincts), et renouvelés chaque jour.
"""
import random

from db import fetchall
from engine.compose import resolve_priority, short_title
from engine.data import cached_catalog
from engine.fit import sound_vec, sound_sim
from engine.params import merged
from engine.vocab import FAMILY_FR
from util import jloads, jdumps, settings_get


def _recent_seeds(user_id: str, day: str) -> set:
    out = set()
    for g in fetchall("""SELECT answers FROM generations WHERE user_id = ? AND day < ?
                         ORDER BY created_at DESC LIMIT 12""", (user_id, day)):
        for s in (jloads(g["answers"], {}) or {}).get("sounds") or []:
            if isinstance(s, dict) and s.get("id"):
                out.add(s["id"])
    return out


def _shown_before(user_id: str, day: str) -> set:
    """Titres réellement proposés les deux matins d'avant (5.35)."""
    from datetime import date, timedelta
    since = (date.fromisoformat(day) - timedelta(days=2)).isoformat()
    out = set()
    for r in fetchall("SELECT ids FROM seeds_shown WHERE user_id = ? AND day >= ? AND day < ?", (user_id, since, day)):
        out |= set(jloads(r["ids"], []))
    return out


def remember_shown(user_id: str, day: str, ids: list):
    from db import execute
    execute("""INSERT INTO seeds_shown (user_id, day, ids) VALUES (?, ?, ?)
               ON CONFLICT (user_id, day) DO NOTHING""", (user_id, day, jdumps(list(ids))))


def suggest(user_id: str, day: str, n: int = 9, exclude=(), keep=(), round_: int = 0) -> list:
    """exclude : titres déjà montrés (renouvellement) ; keep : titres déjà
    cochés, pris en compte pour la diversité mais pas renvoyés."""
    params = merged(settings_get(user_id).get("engine"))
    catalog = cached_catalog(user_id, params)
    tracks, prios = catalog["tracks"], catalog["priorities"]
    wave_w = catalog["wave_weight"]
    recent = _recent_seeds(user_id, day)
    shown = _shown_before(user_id, day) if not round_ else set()
    rng = random.Random(f"{user_id}-{day}-seeds-{round_}")
    exclude, keep = set(exclude), [k for k in keep if k in tracks]
    # (repli : bibliothèque pas encore analysée → tous les titres)
    need_emb = sum(1 for t in tracks.values() if t.get("emb") and t.get("liked")) >= 30
    cands = []
    for t in tracks.values():
        # Seulement des titres dont on a pu écouter l'extrait (analysés par
        # Essentia) : tu peux le réécouter avant de choisir
        if not t.get("f") or (need_emb and not t.get("emb")) or not (t.get("liked") or t.get("heard")) \
                or t["id"] in recent or t["id"] in exclude or t["id"] in keep:
            continue
        status = resolve_priority(t, prios)[0]
        if status == "avoid":
            continue
        liked_days = t.get("liked_days")
        s = (0.9 * min(1.0, t.get("plays_14d", 0) / 4)
             + 0.8 * (wave_w.get(catalog["track_wave"].get(t["id"]), 0) if t.get("liked") else 0)
             + 0.5 * (1.0 if liked_days is not None and liked_days < 30 else 0)
             + 0.4 * min(1.0, t.get("top_short", 0))
             + 0.4 * max(0.0, t.get("momentum", 0))
             + {"must": 0.5, "favorite": 0.4}.get(status, 0)
             - 0.8 * t.get("fatigue", 0)
             - (1.2 if t["id"] in shown else 0)
             + rng.uniform(0, 1.1))
        cands.append((s, t))
    cands.sort(key=lambda x: -x[0])
    cands = cands[:250]
    vec = {t["id"]: sound_vec(t) for _, t in cands}
    vec.update({k: sound_vec(tracks[k]) for k in keep})
    # Diversité : chaque nouveau titre doit sonner autrement que les
    # précédents (et de préférence venir d'un autre genre)
    picked, fams, artists = [tracks[k] for k in keep], {}, set()
    for t in picked:
        fams[t["f"].get("family")] = fams.get(t["f"].get("family"), 0) + 1
        artists.add((t.get("artist_ids") or [None])[0])
    while cands and len(picked) < n + len(keep):
        def gain(x):
            s, t = x
            near = max([sound_sim(vec[t["id"]], vec[p["id"]]) for p in picked] or [0])
            fam = t["f"].get("family")
            a = (t.get("artist_ids") or [None])[0]
            return s - 2.2 * max(0.0, near - 0.45) - 0.35 * fams.get(fam, 0) - (1.0 if a in artists else 0)
        best = max(cands, key=gain)
        cands.remove(best)
        t = best[1]
        picked.append(t)
        fams[t["f"].get("family")] = fams.get(t["f"].get("family"), 0) + 1
        artists.add((t.get("artist_ids") or [None])[0])
    return [{"id": t["id"], "label": short_title(t["name"]), "name": t["name"],
             "artists": t.get("artist_names") or [], "cover": t.get("cover_url"),
             "genre": FAMILY_FR.get(t["f"].get("family"), "")} for t in picked[len(keep):]]
