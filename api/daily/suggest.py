"""Suggestions « à approfondir » : artistes et albums que tu gagnerais à
explorer, repérés automatiquement. Rien n'est appliqué sans toi : l'écran
propose, un bouton les passe en « À explorer », et le moteur distille ensuite
quelques titres inconnus par jour (params.deepen_per_day).

Trois signaux :
- artiste très écouté ou très liké dont tu ne connais que peu de titres ;
- album enregistré que tu n'écoutes presque jamais ;
- artiste découvert grâce à Musester puis adopté (liké ensuite).
"""
from db import fetchall
from util import jloads, days_since, now_iso, state_get, state_set

DISMISS_DAYS = 60


def _dismissed(user_id: str) -> dict:
    d = state_get(user_id, "suggest_dismissed") or {}
    return {k: v for k, v in d.items() if days_since(v) < DISMISS_DAYS}


def dismiss(user_id: str, scope: str, item_id: str):
    d = _dismissed(user_id)
    d[f"{scope}:{item_id}"] = now_iso()
    state_set(user_id, "suggest_dismissed", d)


def suggestions(user_id: str, catalog: dict, limit: int = 12) -> list:
    tracks = catalog["tracks"]
    prios = catalog["priorities"]
    gone = _dismissed(user_id)
    out = {}

    def add(scope, iid, score, reason, kind):
        key = f"{scope}:{iid}"
        if key in gone or prios.get((scope, iid)) or score <= 0:
            return
        if key not in out or out[key]["score"] < score:
            out[key] = {"scope": scope, "id": iid, "score": round(score, 3), "reason": reason, "kind": kind}

    # Titres connus par artiste principal (likés ou écoutés souvent)
    known_n, liked_n = {}, {}
    for t in tracks.values():
        if not (t.get("liked") or t.get("heard")):
            continue
        a = (t.get("artist_ids") or [None])[0]
        if not a:
            continue
        known_n[a] = known_n.get(a, 0) + 1
        if t.get("liked"):
            liked_n[a] = liked_n.get(a, 0) + 1

    # 1. très écouté / liké, mais peu de titres connus
    for a, aff in catalog["artist_aff"].items():
        k = known_n.get(a, 0)
        if not k or k > 5:
            continue
        strong = aff >= 0.35 or liked_n.get(a, 0) >= 3
        if not strong:
            continue
        add("artist", a, aff * (1 - k / 7) + 0.1 * min(3, liked_n.get(a, 0)),
            f"Tu l'écoutes beaucoup, mais tu ne connais que {k} titre{'s' if k > 1 else ''}", "few_known")

    # 2. album enregistré presque jamais écouté
    plays_by_album = {}
    for t in tracks.values():
        if t.get("album_id"):
            plays_by_album[t["album_id"]] = plays_by_album.get(t["album_id"], 0) + t.get("plays_n", 0)
    for r in fetchall("""SELECT s.album_id, s.added_at, a.total_tracks FROM saved_albums s
                         LEFT JOIN albums a ON a.id = s.album_id WHERE s.user_id = ?""", (user_id,)):
        if (r["total_tracks"] or 0) < 4 or not r["added_at"] or days_since(r["added_at"]) < 21:
            continue
        n = plays_by_album.get(r["album_id"], 0)
        if n <= 2:
            add("album", r["album_id"], 0.45 - 0.1 * n,
                "Album enregistré, presque jamais écouté" if n else "Album enregistré, jamais écouté", "saved_unplayed")

    # 3. découvert grâce à Musester, puis adopté
    rows = fetchall("""SELECT p.track_id, MIN(p.proposed_at) AS first, l.added_at FROM proposals p
                       JOIN library l ON l.track_id = p.track_id AND l.user_id = p.user_id AND l.removed_at IS NULL
                       WHERE p.user_id = ? AND p.category IN ('new_artist', 'deep_cut')
                       GROUP BY p.track_id, l.added_at""", (user_id,))
    for r in rows:
        if not r["added_at"] or r["added_at"] < r["first"] or days_since(r["added_at"]) > 120:
            continue
        t = tracks.get(r["track_id"])
        a = (t or {}).get("artist_ids", [None])[0] if t else None
        if a and known_n.get(a, 0) <= 6:
            add("artist", a, 0.55 + 0.05 * liked_n.get(a, 0), "Découvert grâce à Musester, et adopté", "adopted")

    best = sorted(out.values(), key=lambda x: -x["score"])[:limit]
    _describe(best)
    return best


def _describe(items: list):
    arts = [i["id"] for i in items if i["scope"] == "artist"]
    albs = [i["id"] for i in items if i["scope"] == "album"]
    info = {}
    if arts:
        ph = ",".join("?" * len(arts))
        for r in fetchall(f"SELECT id, name, image_url, genres FROM artists WHERE id IN ({ph})", arts):
            info[("artist", r["id"])] = {"name": r["name"], "cover": r["image_url"],
                                         "sub": ", ".join(jloads(r["genres"], [])[:2])}
    if albs:
        ph = ",".join("?" * len(albs))
        for r in fetchall(f"SELECT id, name, artist_names, cover_url, release_date FROM albums WHERE id IN ({ph})", albs):
            info[("album", r["id"])] = {"name": r["name"], "cover": r["cover_url"],
                                        "sub": ", ".join(jloads(r["artist_names"], [])[:2])}
    for i in items:
        d = info.get((i["scope"], i["id"]), {})
        i.update(name=d.get("name") or i["id"], cover=d.get("cover"), sub=d.get("sub") or "")
