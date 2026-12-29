"""Statistiques d'écoute (5.31) : ce que tu écoutes, et ce que Musester t'a
fait découvrir — vraiment écouté, pas seulement proposé.

- Titres découverts grâce à Musester : proposés alors que tu ne les
  connaissais pas (catégorie « nouvel artiste », « titre inconnu d'un artiste
  connu » ou radio, jamais liké ni écouté avant), puis écoutés après la
  proposition, dans la période.
- Artistes découverts : ceux de ces titres proposés comme « nouvel artiste »
  (aucun titre de lui dans ta bibliothèque ni tes écoutes à ce moment-là).
- Likés grâce à Musester : likés dans la période, après avoir été proposés
  alors que tu ne les connaissais pas.
Les écoutes ne remontent qu'à l'arrivée de Musester, sauf si tu as importé
ton historique Spotify.
"""
from collections import Counter
from datetime import datetime, timedelta, timezone

from db import fetchall, fetchone
from util import jloads

UNKNOWN_CATS = ("new_artist", "deep_cut", "radio")


def _since(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")


def _meta(ids: list) -> dict:
    out = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        out.update({r["id"]: r for r in fetchall(f"""SELECT id, name, artist_ids, artist_names, cover_url
                                                    FROM tracks WHERE id IN ({",".join("?" * len(chunk))})""", chunk)})
    return out


# Une écoute de moins de 30 s (historique importé) est un passage, pas une écoute
_HEARD = "(ms_played IS NULL OR ms_played >= 30000)"
_CACHE = {}


def _per_track(user_id: str, ids: list, sql: str) -> dict:
    """Agrégat par titre pour une liste de titres (par lots : SQLite)."""
    out = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        for r in fetchall(sql.format(ph=",".join("?" * len(chunk))), [user_id] + chunk):
            out[r["track_id"]] = r["v"]
    return out


def compute(user_id: str, days: int) -> dict:
    """Les comptes sont faits par la base (5.47) : avant, les 160 000 écoutes
    d'un historique importé étaient chargées à chaque visite (lent, et plus
    de 100 Mo de mémoire). Résultat gardé tant que rien n'a changé."""
    stamp = fetchone("""SELECT (SELECT MAX(played_at) FROM plays WHERE user_id = ?) AS p,
                               (SELECT MAX(proposed_at) FROM proposals WHERE user_id = ?) AS q,
                               (SELECT MAX(added_at) FROM library WHERE user_id = ?) AS l""",
                     (user_id, user_id, user_id))
    key = (user_id, days, _since(days)[:13], tuple((stamp or {}).values()))
    if key in _CACHE:
        return _CACHE[key]
    out = _compute(user_id, days)
    if len(_CACHE) > 20:
        _CACHE.clear()
    _CACHE[key] = out
    return out


def _proposal_memory(user_id: str):
    first_prop, first_cat = {}, {}
    for r in fetchall("""SELECT track_id, proposed_at, category FROM proposals WHERE user_id = ?
                         ORDER BY proposed_at""", (user_id,)):
        if r["track_id"] not in first_prop:
            first_prop[r["track_id"]] = r["proposed_at"]
            first_cat[r["track_id"]] = r["category"]
    liked_at = {r["track_id"]: r["added_at"] for r in fetchall(
        "SELECT track_id, added_at FROM library WHERE user_id = ? AND removed_at IS NULL", (user_id,))}

    def unknown_when_proposed(tid):
        fp = first_prop.get(tid)
        if not fp or first_cat.get(tid) not in UNKNOWN_CATS:
            return False
        la = liked_at.get(tid)
        return not (la and la < fp)
    return first_prop, first_cat, liked_at, unknown_when_proposed


def liked_thanks_ids(user_id: str, since: str = "", memo=None) -> list:
    """Titres likés après que Musester te les a proposés alors que tu ne les
    connaissais pas : la même mesure pour l'historique et les statistiques
    (5.60 ; l'historique comptait aussi un titre que tu avais déjà écouté)."""
    first_prop, _, liked_at, unknown_when_proposed = memo or _proposal_memory(user_id)
    return [t for t, la in liked_at.items() if la >= since and unknown_when_proposed(t) and la >= first_prop[t]]


def _compute(user_id: str, days: int) -> dict:
    since = _since(days)
    tcount = Counter({r["track_id"]: r["n"] for r in fetchall(
        f"""SELECT track_id, COUNT(*) AS n FROM plays WHERE user_id = ? AND played_at >= ? AND {_HEARD}
            GROUP BY track_id""", (user_id, since))})
    oldest = (fetchone("SELECT MIN(played_at) AS m FROM plays WHERE user_id = ?", (user_id,)) or {}).get("m")

    # Ce que tu écoutes
    meta = _meta(list(tcount))
    acount, aname = Counter(), {}
    for tid, m in meta.items():
        ids, names = jloads(m["artist_ids"], []), jloads(m["artist_names"], [])
        if ids:
            acount[ids[0]] += tcount[tid]
            aname[ids[0]] = names[0] if names else "?"
    top_tracks = [{"id": t, "name": meta[t]["name"], "artists": jloads(meta[t]["artist_names"], []),
                   "cover": meta[t]["cover_url"], "plays": n}
                  for t, n in tcount.most_common(30) if t in meta][:10]
    a_cover = {}
    for t, _ in tcount.most_common():
        m = meta.get(t)
        ids = jloads(m["artist_ids"], []) if m else []
        if ids and ids[0] not in a_cover:
            a_cover[ids[0]] = m["cover_url"]
    top_artists = [{"id": a, "name": aname[a], "plays": n, "cover": a_cover.get(a)} for a, n in acount.most_common(10)]

    # Ce que Musester t'a fait découvrir
    first_prop, first_cat, liked_at, unknown_when_proposed = _proposal_memory(user_id)

    # Première écoute et écoutes totales : seulement pour les titres proposés
    proposed = [t for t in first_prop if unknown_when_proposed(t)]
    first_play = _per_track(user_id, proposed, """SELECT track_id, MIN(played_at) AS v FROM plays
                                                  WHERE user_id = ? AND track_id IN ({ph}) GROUP BY track_id""")
    discovered = [t for t, fp in first_play.items() if fp >= since and fp >= first_prop[t]]
    all_plays = Counter(_per_track(user_id, discovered, """SELECT track_id, COUNT(*) AS v FROM plays
                                                           WHERE user_id = ? AND track_id IN ({ph})
                                                           GROUP BY track_id"""))
    disc_meta = _meta(discovered)
    new_artists = {jloads(disc_meta[t]["artist_ids"], ["?"])[0] for t in discovered
                   if t in disc_meta and first_cat.get(t) == "new_artist"}
    disc_sorted = sorted((t for t in discovered if t in disc_meta), key=lambda t: -all_plays[t])
    na_list, seen = [], set()
    for t in disc_sorted:
        m = disc_meta[t]
        a = jloads(m["artist_ids"], ["?"])[0]
        if a in new_artists and a not in seen:
            seen.add(a)
            na_list.append({"id": a, "name": (jloads(m["artist_names"], ["?"]) or ["?"])[0], "cover": m["cover_url"],
                            "plays": sum(all_plays[x] for x in disc_sorted
                                         if jloads(disc_meta[x]["artist_ids"], ["?"])[0] == a)})
    liked_thanks = liked_thanks_ids(user_id, since, (first_prop, first_cat, liked_at, unknown_when_proposed))
    lk_meta = _meta(liked_thanks)
    return {
        "days": days, "plays": sum(tcount.values()), "oldest_play": oldest,
        "top_tracks": top_tracks, "top_artists": top_artists,
        "discovered_tracks": len(discovered), "discovered_artists": len(new_artists),
        "liked_thanks": len(liked_thanks),
        "discovered_list": [{"id": t, "name": disc_meta[t]["name"], "artists": jloads(disc_meta[t]["artist_names"], []),
                             "cover": disc_meta[t]["cover_url"], "plays": all_plays[t]} for t in disc_sorted[:10]],
        "new_artists_list": na_list[:10],
        "liked_examples": [{"id": t, "name": lk_meta[t]["name"], "artists": jloads(lk_meta[t]["artist_names"], []),
                            "cover": lk_meta[t]["cover_url"]} for t in liked_thanks[-6:][::-1] if t in lk_meta],
    }
