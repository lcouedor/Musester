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

from db import fetchall
from util import jloads

UNKNOWN_CATS = ("new_artist", "deep_cut", "radio")


def _since(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")


def _meta(ids: list) -> dict:
    if not ids:
        return {}
    ph = ",".join("?" * len(ids))
    return {r["id"]: r for r in fetchall(f"""SELECT id, name, artist_ids, artist_names, cover_url
                                            FROM tracks WHERE id IN ({ph})""", ids)}


def compute(user_id: str, days: int) -> dict:
    since = _since(days)
    plays = fetchall("SELECT track_id, played_at, ms_played FROM plays WHERE user_id = ? ORDER BY played_at",
                     (user_id,))
    first_play = {}
    for p in plays:
        first_play.setdefault(p["track_id"], p["played_at"])
    # Une écoute de moins de 30 s (historique importé) est un passage, pas une écoute
    in_range = [p for p in plays if p["played_at"] >= since and (p["ms_played"] is None or p["ms_played"] >= 30000)]
    oldest = plays[0]["played_at"] if plays else None

    # Ce que tu écoutes
    tcount = Counter(p["track_id"] for p in in_range)
    meta = _meta(list(tcount))
    acount, aname = Counter(), {}
    for tid, n in tcount.items():
        m = meta.get(tid)
        if not m:
            continue
        ids, names = jloads(m["artist_ids"], []), jloads(m["artist_names"], [])
        if ids:
            acount[ids[0]] += n
            aname[ids[0]] = names[0] if names else "?"
    top_tracks = [{"id": t, "name": meta[t]["name"], "artists": jloads(meta[t]["artist_names"], []),
                   "cover": meta[t]["cover_url"], "plays": n}
                  for t, n in tcount.most_common(30) if t in meta][:10]
    a_cover = {}
    for t, m in meta.items():
        ids = jloads(m["artist_ids"], [])
        if ids and ids[0] not in a_cover:
            a_cover[ids[0]] = m["cover_url"]
    top_artists = [{"id": a, "name": aname[a], "plays": n, "cover": a_cover.get(a)} for a, n in acount.most_common(10)]

    # Ce que Musester t'a fait découvrir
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

    discovered = [t for t, fp in first_play.items()
                  if fp >= since and unknown_when_proposed(t) and fp >= first_prop[t]]
    disc_meta = _meta(discovered)
    new_artists = {jloads(disc_meta[t]["artist_ids"], ["?"])[0] for t in discovered
                   if t in disc_meta and first_cat.get(t) == "new_artist"}
    all_plays = Counter(p["track_id"] for p in plays)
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
    liked_thanks = [t for t, la in liked_at.items() if la >= since and unknown_when_proposed(t) and la >= first_prop[t]]
    lk_meta = _meta(liked_thanks)
    return {
        "days": days, "plays": len(in_range), "oldest_play": oldest,
        "top_tracks": top_tracks, "top_artists": top_artists,
        "discovered_tracks": len(discovered), "discovered_artists": len(new_artists),
        "liked_thanks": len(liked_thanks),
        "discovered_list": [{"id": t, "name": disc_meta[t]["name"], "artists": jloads(disc_meta[t]["artist_names"], []),
                             "cover": disc_meta[t]["cover_url"], "plays": all_plays[t]} for t in disc_sorted[:10]],
        "new_artists_list": na_list[:10],
        "liked_examples": [{"id": t, "name": lk_meta[t]["name"], "artists": jloads(lk_meta[t]["artist_names"], []),
                            "cover": lk_meta[t]["cover_url"]} for t in liked_thanks[-6:][::-1] if t in lk_meta],
    }
