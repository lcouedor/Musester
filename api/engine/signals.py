"""Signaux d'écoute déduits de l'historique (pur, sans IO).

Spotify ne remonte par l'API que les écoutes de 30 s ou plus, sans dire si
le titre a été écouté jusqu'au bout. On en déduit :

- skips (jamais destructeurs : ils alimentent seulement la fatigue) :
  A. écart entre deux écoutes nettement plus court que la durée du titre →
     écoute partielle. Une écoute suivie d'une longue pause est neutre (tu as
     arrêté la musique, tu n'as pas skippé) ;
  B. écoute d'une playlist Musester dans l'ordre : un titre absent entre deux
     titres remontés a été passé (seulement pour de petits sauts, pour ne pas
     confondre avec la lecture aléatoire) ;
  C. historique importé : reason_end = 'fwdbtn' = vrai skip ; endplay,
     logout… = arrêt de l'écoute, pas un skip.
- boucles : le même titre deux fois de suite = signal positif très fort ;
- lectures depuis une playlist Musester (context_uri) = signal positif fiable.

Spotify ne documente pas si `played_at` marque le début ou la fin d'une
écoute : la convention est déduite des données elles-mêmes (l'écart entre
deux écoutes colle-t-il plutôt à la durée du titre précédent ou du suivant ?).
"""
import math
from datetime import datetime

SESSION_GAP_S = 20 * 60     # au-delà : nouvelle session (pause, pas un skip)
PARTIAL_RATIO = 0.5         # écouté moins de la moitié → écoute partielle


def _ts(p) -> float:
    v = p["played_at"]
    if isinstance(v, datetime):
        return v.timestamp()
    return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()


def played_at_marks_end(seq: list, durations: dict) -> bool:
    """True si played_at semble marquer la FIN d'une écoute (l'écart entre i
    et i+1 ≈ durée de i+1), False si c'est le début (écart ≈ durée de i)."""
    start = end = 0
    for a, b in zip(seq, seq[1:]):
        gap = b["_t"] - a["_t"]
        if gap <= 0 or gap > SESSION_GAP_S:
            continue
        da, db = durations.get(a["track_id"]), durations.get(b["track_id"])
        if da and abs(gap - da / 1000) < 8:
            start += 1
        if db and abs(gap - db / 1000) < 8:
            end += 1
    return end >= start


def analyze(plays: list, durations: dict, playlists: dict = None, members: dict = None) -> dict:
    """plays : [{track_id, played_at, context_uri?, reason_end?, ms_played?, source?}]
    durations : {track_id: ms}. playlists : {spotify_id: [track_ids dans l'ordre]}
    (playlists Musester). → {track_id: {"skips": [t…], "loops": n, "musester": n}}
    (les skips sont horodatés pour alimenter la fatigue)."""
    playlists = playlists or {}
    # Titres qu'un emplacement a vraiment proposés (sinon : ordre actuel)
    members = {k: set(v) for k, v in (members or playlists).items()}
    seq = sorted((dict(p, _t=_ts(p)) for p in plays), key=lambda p: p["_t"])
    out = {}

    def st(tid):
        return out.setdefault(tid, {"skips": [], "loops": 0, "musester": 0})

    api = [p for p in seq if (p.get("source") or "api") == "api"]
    marks_end = played_at_marks_end(api, durations)

    for i, p in enumerate(seq):
        tid = p["track_id"]
        uri = p.get("context_uri") or ""
        if uri.startswith("spotify:playlist:") and tid in members.get(uri.split(":")[-1], ()):
            st(tid)["musester"] += 1
        # C. historique importé : la raison de fin dit tout
        if p.get("reason_end"):
            dur = durations.get(tid)
            if p["reason_end"] == "fwdbtn" and not (dur and (p.get("ms_played") or 0) >= 0.9 * dur):
                st(tid)["skips"].append(p["_t"])
            continue
        if i and seq[i - 1]["track_id"] == tid and p["_t"] - seq[i - 1]["_t"] < SESSION_GAP_S:
            st(tid)["loops"] += 1

    # A. écart entre deux écoutes (API seulement)
    for a, b in zip(api, api[1:]):
        gap = b["_t"] - a["_t"]
        if gap <= 0:
            continue
        # Le titre dont on mesure l'écoute : le suivant si played_at = fin
        t = b if marks_end else a
        dur = durations.get(t["track_id"])
        if not dur:
            continue
        if not marks_end and gap > dur / 1000 + SESSION_GAP_S:
            continue  # dernière écoute avant une pause : neutre
        if gap > SESSION_GAP_S and gap > dur / 1000:
            continue
        if gap < PARTIAL_RATIO * dur / 1000:
            st(t["track_id"])["skips"].append(t["_t"])

    # B. ordre d'une playlist Musester
    for a, b in zip(api, api[1:]):
        ua, ub = a.get("context_uri") or "", b.get("context_uri") or ""
        if not ua.startswith("spotify:playlist:") or ua != ub or b["_t"] - a["_t"] > SESSION_GAP_S:
            continue
        order = playlists.get(ua.split(":")[-1])
        if not order or a["track_id"] not in order or b["track_id"] not in order:
            continue
        ia, ib = order.index(a["track_id"]), order.index(b["track_id"])
        if 1 < ib - ia <= 4:  # petit saut vers l'avant : les titres entre ont été passés
            for tid in order[ia + 1:ib]:
                st(tid)["skips"].append((a["_t"] + b["_t"]) / 2)
    return out


# ------------------------------------------------------ fatigue et cycle de vie
def fatigue(play_ages: list, skip_ages: list, loops: int, tolerance: float, half_life: float = 10.0) -> dict:
    """play_ages / skip_ages : âges en jours. Exposition courte (demi-vie
    ~10 j) sur écoutes + skips, divisée par la tolérance propre au titre.
    Pénalité logistique : rien sous le seuil, chute rapide au-delà. Une
    écoute en boucle compte moitié moins dans la fatigue."""
    expo = sum(0.5 ** (d / half_life) for d in play_ages) + sum(0.5 ** (d / half_life) for d in skip_ages)
    expo -= 0.5 * min(loops, len(play_ages)) * (0.5 ** (min(play_ages) / half_life) if play_ages else 0)
    f = max(0.0, expo) / max(0.5, tolerance)
    pen = 1 / (1 + math.exp(-6 * (f - 1)))
    if f < 0.5:
        pen = 0.0
    return {"exposure": round(expo, 2), "fatigue": round(f, 2), "penalty": round(pen, 3)}


def momentum(play_ages: list) -> float:
    """Écoutes des 14 derniers jours comparées aux 14 précédents ∈ [-1, 1]."""
    a = sum(1 for d in play_ages if d <= 14)
    b = sum(1 for d in play_ages if 14 < d <= 28)
    return (a - b) / (a + b + 1)


def phase(play_ages: list, liked_days, fat: dict, mom: float) -> str:
    """découverte → boucle → plateau → saturation → dormant → revival."""
    n = len(play_ages)
    recent = sum(1 for d in play_ages if d <= 14)
    if fat["penalty"] >= 0.5:
        return "saturation"
    older = [d for d in play_ages if d > 14]
    if recent and older and min(older) - 14 >= 90 and len(older) >= 3:
        return "revival"  # revenu après une longue absence
    if n >= 3 and min(play_ages) > 90:
        return "dormant"
    if recent >= 5 and mom > 0.2:
        return "loop"
    if (liked_days is not None and liked_days <= 21) and n < 5:
        return "discovery"
    if n >= 3:
        return "plateau"
    return "discovery" if liked_days is not None and liked_days <= 60 else "dormant" if n else "unknown"


PHASE_FR = {"discovery": "découverte", "loop": "en boucle", "plateau": "plateau", "saturation": "saturé",
            "dormant": "en sommeil", "revival": "retour en grâce", "unknown": ""}


def playlist_reach(proposals: list, plays: list) -> dict:
    """Jusqu'où chaque playlist proposée a été écoutée.
    proposals : [{playlist_id, day, track_id, position, proposed_at}]
    plays : [{track_id, played_at, context_uri}]
    → {(playlist_id, day): {"reached": position max atteinte (-1 = jamais
    lancée), "heard": {track_ids écoutés depuis la playlist}}}.
    Une écoute compte pour la proposition de cette playlist si elle vient de
    cette playlist, après la proposition et avant la suivante (l'emplacement
    est rempli à nouveau à chaque génération)."""
    groups = {}
    for p in proposals:
        g = groups.setdefault((p["playlist_id"], p["day"]), {"at": p["proposed_at"], "pos": {}})
        g["at"] = min(g["at"], p["proposed_at"])
        if p.get("position") is not None:
            g["pos"][p["track_id"]] = p["position"]
    by_pl = {}
    for (pid, day), g in groups.items():
        by_pl.setdefault(pid, []).append((g["at"], day))
    for pid in by_pl:
        by_pl[pid].sort()
    out = {k: {"reached": -1, "heard": set()} for k in groups}
    for pl in plays:
        uri = pl.get("context_uri") or ""
        if not uri.startswith("spotify:playlist:"):
            continue
        pid = uri.split(":")[-1]
        windows = by_pl.get(pid)
        if not windows:
            continue
        at = pl["played_at"]
        cur = None
        for start, day in windows:
            if start <= at:
                cur = day
            else:
                break
        if cur is None:
            continue
        g, o = groups[(pid, cur)], out[(pid, cur)]
        pos = g["pos"].get(pl["track_id"])
        if pos is not None:
            o["heard"].add(pl["track_id"])
            o["reached"] = max(o["reached"], pos)
    return out
