"""Détection automatique des vagues de likes.

Une vague = suite de likes où deux likes consécutifs sont séparés de moins de
`gap_days`, sans s'étaler sur plus de `max_span_days`. Pondération :
floor + (1 − floor) · 2^(−âge / demi-vie), l'âge étant compté depuis le
DERNIER like de la vague. La taille de la vague n'entre pas dans le poids :
tous ses morceaux partagent le même signal.
"""
from datetime import datetime, timezone

from util import parse_iso


def detect(liked: list, params: dict, now: datetime = None) -> tuple:
    """liked: [(track_id, added_at_iso)] → (waves, track_wave)
    waves: [{id, start, end, size, age_days, weight}] du plus récent au plus ancien
    track_wave: {track_id: wave_id}"""
    p = params["waves"]
    now = now or datetime.now(timezone.utc)
    items = sorted(((parse_iso(a), t) for t, a in liked if parse_iso(a)), key=lambda x: x[0])
    groups = []
    for dt, tid in items:
        if groups:
            g = groups[-1]
            gap = (dt - g["last"]).total_seconds() / 86400
            span = (dt - g["first"]).total_seconds() / 86400
            if gap <= p["gap_days"] and span <= p["max_span_days"]:
                g["tracks"].append(tid)
                g["last"] = dt
                continue
        groups.append({"first": dt, "last": dt, "tracks": [tid]})

    waves, track_wave = [], {}
    for i, g in enumerate(reversed(groups)):
        age = max(0.0, (now - g["last"]).total_seconds() / 86400)
        weight = p["floor"] + (1 - p["floor"]) * 0.5 ** (age / p["half_life_days"])
        wid = f"w{len(groups) - i}"
        waves.append({
            "id": wid,
            "start": g["first"].strftime("%Y-%m-%d"),
            "end": g["last"].strftime("%Y-%m-%d"),
            "size": len(g["tracks"]),
            "age_days": round(age, 1),
            "weight": round(weight, 3),
            "tracks": g["tracks"],
        })
        for t in g["tracks"]:
            track_wave[t] = wid
    return waves, track_wave
