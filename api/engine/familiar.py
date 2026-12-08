"""Ce dont tu te souviens (5.45) : une écoute compte de moins en moins avec
le temps (demi-vie d'un an). Un titre écouté 5 fois il y a 5 ans pèse
5 / 32 ≈ 0.16 : s'il revient, c'est une redécouverte, pas un titre connu.

- REMEMBERED : seuil au-delà duquel un titre est « connu » (une écoute ces
  deux derniers mois, 2 il y a un an, 4 il y a deux ans) ; en dessous, il
  peut revenir comme découverte.
- Un titre oublié mais beaucoup écouté autrefois (≥ PAST_PLAYS écoutes) est
  une redécouverte : il est proposé comme une découverte, présenté comme tel.
- Artiste connu par l'écoute : ses titres ensemble pèsent ARTIST_KNOWN.
Les écoutes de moins de 30 s (passées) ne comptent pas.
"""
from datetime import datetime, timezone

from db import fetchall

HALF_LIFE_DAYS = 365
REMEMBERED = 0.9
PAST_PLAYS = 3
ARTIST_KNOWN = 3.0


def _rows(user_id: str, ids=None) -> list:
    """(titre, mois, écoutes) : le mois suffit à une demi-vie d'un an."""
    if ids is not None:
        ids = list(dict.fromkeys(ids))
        out = []
        for i in range(0, len(ids), 500):
            out += _query(user_id, ids[i:i + 500])
        return out
    return _query(user_id, None)


def _query(user_id: str, ids) -> list:
    cond, args = "", [user_id]
    if ids is None:
        # Au-delà de 5 ans, une écoute pèse moins de 1/32 : sans objet, et
        # l'historique complet ne se charge pas en mémoire pour rien
        from datetime import timedelta
        cond = " AND played_at >= ?"
        args.append((datetime.now(timezone.utc) - timedelta(days=5 * 365)).strftime("%Y-%m-%d"))
    else:
        if not ids:
            return []
        cond = f" AND track_id IN ({','.join('?' * len(ids))})"
        args += ids
    return fetchall(f"""SELECT track_id, SUBSTR(played_at, 1, 7) AS m, COUNT(*) AS n FROM plays
                        WHERE user_id = ? AND (ms_played IS NULL OR ms_played >= 30000){cond}
                        GROUP BY track_id, SUBSTR(played_at, 1, 7)""", args)


def _age_days(month: str, now: datetime) -> float:
    try:
        y, m = int(month[:4]), int(month[5:7])
    except (TypeError, ValueError):
        return 1e4
    mid = datetime(y, m, 15, tzinfo=timezone.utc)
    return max(0.0, (now - mid).total_seconds() / 86400)


def scores(user_id: str, ids=None) -> dict:
    """→ {titre: {"fam": souvenir actuel, "n": écoutes en tout, "last": année}}."""
    now = datetime.now(timezone.utc)
    out = {}
    for r in _rows(user_id, ids):
        d = out.setdefault(r["track_id"], {"fam": 0.0, "n": 0, "last": ""})
        d["fam"] += r["n"] * 0.5 ** (_age_days(r["m"], now) / HALF_LIFE_DAYS)
        d["n"] += r["n"]
        d["last"] = max(d["last"], r["m"] or "")
    return out


def remembered(user_id: str, ids) -> set:
    """Titres parmi ids dont tu te souviens encore : pas des découvertes."""
    return {t for t, d in scores(user_id, ids).items() if d["fam"] >= REMEMBERED}


def is_rediscovery(d: dict) -> bool:
    return bool(d) and d["fam"] < REMEMBERED and d["n"] >= PAST_PLAYS
