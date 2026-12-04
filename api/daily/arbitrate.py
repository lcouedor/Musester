"""« À trancher » : les titres où l'IA et l'écoute (Essentia) se contredisent
nettement, classés par impact, pour que tu décides en écoutant l'extrait.

Chaque décision :
- devient une correction humaine de la caractéristique (elle prime ensuite
  sur l'IA et sur l'audio) ;
- est gardée comme étiquette de vérité dans `arbitrations`, qui sert à
  calibrer la fusion (engine/audio.calibration).
« Je ne sais pas » retire le titre de la liste sans rien corriger.
"""
import json
import re
import time
import unicodedata
import urllib.parse
import urllib.request

from db import fetchall, fetchone, execute
from engine import audio as AU
from util import jdumps, jloads, now_iso

LABELS = {
    "energy": ("Énergie", {1: "Très calme", 2: "Calme", 3: "Modérée", 4: "Énergique", 5: "À fond"}),
    # 3 choix seulement : « un peu » contre « moyennement », personne ne sait
    # trancher (et la calibration compte juste à un cran près)
    "danceability": ("Ça danse ?", {2: "Pas vraiment", 3: "Un peu", 4: "Oui, ça danse"}),
    "vocals": ("Voix", {"instrumental": "Instrumental", "sparse": "Quelques voix", "vocal": "Chanté"}),
}
HUMAN = ("human", "consolidated")
SETTLED_N, SETTLED_GAP = 15, 0.3


def settled(calib: dict) -> set:
    """Caractéristiques où tes réponses ont déjà tranché nettement entre l'IA
    et l'écoute : la fusion suit le gagnant, inutile de te redemander."""
    return {k for k, s in ((calib or {}).get("features") or {}).items()
            if s.get("n", 0) >= SETTLED_N and abs(s.get("ai", 0) - s.get("audio", 0)) >= SETTLED_GAP}


def pending(user_id: str, catalog: dict, params: dict, limit: int = 30) -> dict:
    meta = catalog.get("meta") or {}
    done = {(r["track_id"], r["feature"]) for r in fetchall(
        "SELECT track_id, feature FROM arbitrations WHERE user_id = ?", (user_id,))}
    calib = AU.calibration(user_id, params)
    skip = settled(calib)
    items = []
    for tid, t in catalog["tracks"].items():
        a = t.get("audio")
        m = meta.get(tid)
        if not a or not m:
            continue
        ai = {k: (m.get(k) or {}).get("ai_value") for k in AU.ARBITRATED}
        feats = []
        for k, v_ai, v_au, force in AU.disagreements(ai, a):
            if k in skip or (tid, k) in done or (m.get(k) or {}).get("source") in HUMAN:
                continue
            feats.append({"feature": k, "label": LABELS[k][0], "ai": v_ai, "audio": v_au, "force": round(force, 2),
                          "options": [{"value": v, "label": lab} for v, lab in LABELS[k][1].items()],
                          "applied": (m.get(k) or {}).get("source") == "audio"})
        if not feats:
            continue
        # Impact : ce que tu écoutes et ce qui sort souvent dans tes playlists
        # d'abord ; un écart fort compte plus qu'un écart limite.
        status_w = 1.0 if t.get("liked") else (0.7 if t.get("heard") else 0.45)
        use = 1 + 0.5 * min(3.0, t.get("plays_decay") or 0) + 0.4 * (t.get("top_short") or 0) \
            + (0.4 if t.get("ever_proposed") else 0)
        impact = status_w * use * (0.6 + 0.4 * max(f["force"] for f in feats)) * (1 + 0.15 * (len(feats) - 1))
        items.append({"id": tid, "name": t["name"], "artists": t.get("artist_names") or [],
                      "cover": t.get("cover_url"), "liked": t.get("liked"),
                      "ai_known": (m.get("known") or {}).get("value", True) is not False,
                      "impact": round(impact, 3), "features": feats})
    items.sort(key=lambda x: -x["impact"])
    return {"total": len(items), "items": items[:limit], "calibration": {**calib, "settled": sorted(skip)},
            "analyzed": sum(1 for t in catalog["tracks"].values() if t.get("audio")),
            "tracks": sum(1 for t in catalog["tracks"].values() if t.get("f"))}


def decide(user_id: str, tid: str, feature: str, value, conf_human: float) -> dict:
    """value = la bonne valeur, ou None pour « je ne sais pas »."""
    if feature not in AU.ARBITRATED:
        raise ValueError("Caractéristique non arbitrable")
    ai_row = fetchone("SELECT data FROM track_ai WHERE track_id = ?", (tid,))
    au_row = fetchone("SELECT features FROM audio_analysis WHERE track_id = ? AND status = 'ok'", (tid,))
    ai_v = (jloads(ai_row["data"]) or {}).get(feature) if ai_row else None
    au_v = AU.derive(jloads(au_row["features"], {}) or {}).get(feature) if au_row else None
    if value is None:
        choice = "unsure"
    else:
        if value not in LABELS[feature][1]:
            raise ValueError("Valeur invalide")
        choice = "ai" if value == ai_v else ("audio" if value == au_v else "other")
    now = now_iso()
    execute("""INSERT INTO arbitrations (user_id, track_id, feature, ai_value, audio_value, choice, value, decided_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (user_id, track_id, feature) DO UPDATE SET ai_value = excluded.ai_value,
               audio_value = excluded.audio_value, choice = excluded.choice, value = excluded.value,
               decided_at = excluded.decided_at""",
            (user_id, tid, feature, jdumps(ai_v), jdumps(au_v), choice, jdumps(value), now))
    if value is not None:
        execute("""INSERT INTO feature_overrides (user_id, track_id, feature, value, source, confidence, updated_at)
                   VALUES (?, ?, ?, ?, 'human', ?, ?)
                   ON CONFLICT (user_id, track_id, feature) DO UPDATE SET value = excluded.value,
                   source = excluded.source, confidence = excluded.confidence, updated_at = excluded.updated_at""",
                (user_id, tid, feature, jdumps(value), conf_human, now))
    return {"choice": choice}


def preview_url(tid: str):
    """Extrait de 30 s jouable maintenant, ou None. Les liens Deezer sont
    signés et expirent (~15 min) : on en redemande un frais et on vérifie
    son échéance (l'API Deezer sert parfois une réponse en cache, déjà
    périmée) ; iTunes est stable et sert de recours."""
    r = fetchone("SELECT source, source_id, preview_url FROM audio_analysis WHERE track_id = ?", (tid,))
    if r and r["source"] == "itunes" and r["preview_url"]:
        return r["preview_url"]
    if r and r["source"] == "deezer" and r["source_id"]:
        url = _deezer(f"https://api.deezer.com/track/{r['source_id']}")
        if url:
            return url
    t = fetchone("SELECT isrc, name, artist_names FROM tracks WHERE id = ?", (tid,))
    if not t:
        return None
    if t["isrc"]:
        url = _deezer(f"https://api.deezer.com/track/isrc:{t['isrc']}")
        if url:
            return url
    return _itunes(t["name"], (jloads(t["artist_names"], []) or [""])[0])


def previews(tids) -> dict:
    """{track_id: lien jouable ou None}, en parallèle."""
    from concurrent.futures import ThreadPoolExecutor
    tids = list(dict.fromkeys(tids))[:40]
    with ThreadPoolExecutor(8) as pool:
        return dict(zip(tids, pool.map(preview_url, tids)))


def _get(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "musester/1.0", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=8) as resp:
        return json.load(resp) or {}


def _fresh(url: str) -> bool:
    m = re.search(r"exp=(\d+)", url or "")
    return not m or int(m.group(1)) > time.time() + 120


def _deezer(url: str):
    for bust in ("", f"{'&' if '?' in url else '?'}_={int(time.time() * 1000)}"):
        try:
            p = _get(url + bust).get("preview")
        except Exception:
            return None
        if not p:
            return None
        if _fresh(p):
            return p
    return None


def _norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return "".join(c for c in s if c.isalnum() or c == " ").strip()


def _itunes(name: str, artist: str):
    title = (name or "").split(" - ")[0].split(" (")[0]
    na, nt = _norm(artist), _norm(title)
    try:
        q = urllib.parse.quote(f"{artist} {title}")
        for d in _get(f"https://itunes.apple.com/search?term={q}&entity=song&limit=8&country=FR").get("results") or []:
            if d.get("previewUrl") and _norm(d.get("artistName")) == na and nt in _norm(d.get("trackName")):
                return d["previewUrl"]
    except Exception:
        pass
    return None
