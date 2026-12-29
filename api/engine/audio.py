"""Analyse audio (Essentia) : lecture des mesures, fusion avec l'IA, désaccords
à trancher et calibration.

L'audio est mesuré hors du serveur (tools/essentia/analyze.py, sur ton PC ou
en tâche planifiée) sur l'extrait de 30 s du titre, et rangé dans la table
audio_analysis : probabilités brutes des modèles + empreinte sonore. Les
valeurs Musester (énergie 1-5, voix…) sont déduites ici, ce qui permet de
changer la correspondance sans tout réanalyser.

Rôles :
- l'audio fait foi pour ce qu'il ENTEND (voix / instrumental, énergie,
  danse, tempo) quand l'IA ne connaît pas le titre ou doute ;
- l'IA garde le genre, le sous-genre, les paroles, les contextes ;
- tes corrections passent toujours avant les deux ;
- un titre sans analyse audio (nouveau like pas encore analysé) garde la
  classification IA seule : il n'est jamais écarté pour autant.

Quand les deux se contredisent nettement, le titre part dans « À trancher ».
Chaque arbitrage devient une correction humaine ET une étiquette de
vérité : au-delà de ~50 arbitrages, on mesure qui de l'IA ou de l'audio a
raison le plus souvent, caractéristique par caractéristique, et la règle de
fusion suit (calibration automatique).
"""
import math
from array import array

from db import fetchall
from util import jloads

AUDIO_FEATURES = ("vocals", "energy", "danceability", "tempo")
# Caractéristiques soumises à l'arbitrage (le tempo, trop flou des deux
# côtés, n'est pas proposé)
ARBITRATED = ("energy", "vocals", "danceability")
MODEL = "essentia-effnet-1"
DANCE_CUTS = (0.402, 0.889, 0.9933, 0.9991)


# ------------------------------------------------------------ mesures → valeurs
def derive(raw: dict) -> dict:
    """Probabilités Essentia → valeurs au format Musester."""
    if not raw:
        return {}
    out = {}
    inst = raw.get("instrumental")
    if inst is not None:
        # Les guitares saturées trompent le détecteur de voix (un solo de
        # metal passe pour de l'instrumental) : seuil bien plus haut si agressif
        hi = 0.95 if (raw.get("aggressive") or 0) >= 0.8 else 0.7
        out["vocals"] = "instrumental" if inst >= hi else ("vocal" if inst <= 0.3 else "sparse")
    dance = raw.get("danceable")
    if dance is not None:
        # Le détecteur sature (médiane 0,92 ; 30 % des titres ≥ 0,98) : en
        # linéaire, 58 % des titres sortaient « Carrément » et la danse
        # faisait l'essentiel des désaccords. Seuils par quantiles (5.21),
        # calés sur la répartition de l'IA sur 1 365 titres : l'audio tombe
        # alors juste (à un cran) 23 fois sur 32 au lieu de 9.
        out["danceability"] = 1 + sum(dance >= x for x in DANCE_CUTS)
    e = energy_x(raw)
    if e is not None:
        out["energy"] = max(1, min(5, int(1 + 4 * e + 0.5)))
    bpm = raw.get("bpm")
    if bpm:
        # Le détecteur double parfois le tempo d'un titre calme
        if bpm > 150 and (e or 0) < 0.5:
            bpm /= 2
        out["tempo"] = "slow" if bpm < 88 else ("fast" if bpm >= 128 else "mid")
        out["bpm"] = round(bpm)
    return out


def energy_x(raw: dict):
    """Intensité perçue ∈ [0,1] : éveil (modèle DEAM, échelle 1-9) +
    agressivité + absence de détente + entrain rythmique. Réglée sur 46
    titres connus (piano solo ≈ 1, ballade ≈ 2, pop dansante ≈ 4, metal ≈ 5)."""
    ar = raw.get("arousal")
    if ar is None or raw.get("aggressive") is None:
        return None
    a = min(1.0, max(0.0, (ar - 3) / 4))
    e = (0.5 * a + 0.4 * raw["aggressive"] + 0.25 * (1 - raw.get("relaxed", 0.5))
         + 0.2 * raw.get("danceable", 0.5))
    return min(1.0, max(0.0, e))


# ------------------------------------------------------------ chargement
def load(track_ids=None) -> dict:
    """→ {track_id: {"raw", "a" (valeurs dérivées), "emb"}} (analyses réussies)."""
    want = set(track_ids) if track_ids is not None else None
    if want is not None and len(want) <= 200:
        if not want:
            return {}
        ph = ",".join("?" * len(want))
        rows = fetchall(f"""SELECT track_id, features, embedding FROM audio_analysis
                            WHERE status = 'ok' AND track_id IN ({ph})""", list(want))
    else:
        # Copie en mémoire, seules les nouvelles analyses sont relues (5.59)
        from engine.tablecache import audio_rows
        rows = [{"track_id": k, "features": f, "embedding": e} for k, (f, e) in audio_rows().items()
                if want is None or k in want]
    out = {}
    for r in rows:
        if want is not None and r["track_id"] not in want:
            continue
        raw = jloads(r["features"], {}) or {}
        out[r["track_id"]] = {"raw": raw, "a": derive(raw), "emb": jloads(r["embedding"])}
    return out


def center_embeddings(audio: dict):
    """Empreintes centrées sur la moyenne de ta bibliothèque puis normées :
    sans ça, deux titres quelconques se ressemblent déjà à ~0,4 (composante
    commune à toute musique) et la similarité discrimine mal."""
    embs = [v["emb"] for v in audio.values() if v.get("emb")]
    if not embs:
        return
    d = len(embs[0])
    mean = [sum(e[i] for e in embs if len(e) == d) / len(embs) for i in range(d)]
    for v in audio.values():
        e = v.get("emb")
        if not e or len(e) != d:
            v["emb"] = None
            continue
        c = [x - m for x, m in zip(e, mean)]
        n = math.sqrt(sum(x * x for x in c)) or 1.0
        # Tableau de flottants (5.60) : 0,5 Ko par titre au lieu de 2 Ko en tuple
        v["emb"] = array("d", (x / n for x in c))


# ------------------------------------------------------------ fusion
def calibration(user_id: str, params: dict) -> dict:
    """Taux de justesse de l'IA et de l'audio sur tes arbitrages, par
    caractéristique. Actif à partir de params.audio.calib_min arbitrages au
    total (et 8 sur la caractéristique)."""
    rows = fetchall("""SELECT feature, ai_value, audio_value, value FROM arbitrations
                       WHERE user_id = ? AND choice != 'unsure'""", (user_id,))
    stats = {}
    for r in rows:
        s = stats.setdefault(r["feature"], {"n": 0, "ai": 0, "audio": 0})
        v, ai, au = jloads(r["value"]), jloads(r["ai_value"]), jloads(r["audio_value"])
        s["n"] += 1
        s["ai"] += _close(r["feature"], ai, v)
        s["audio"] += _close(r["feature"], au, v)
    total = sum(s["n"] for s in stats.values())
    pa = params.get("audio") or {}
    active = total >= pa.get("calib_min", 50)
    out = {"total": total, "active": active, "min": pa.get("calib_min", 50), "features": {}}
    for k, s in stats.items():
        acc_ai, acc_au = s["ai"] / s["n"], s["audio"] / s["n"]
        winner = None
        if active and s["n"] >= 8 and abs(acc_ai - acc_au) >= 0.1:
            winner = "audio" if acc_au > acc_ai else "ai"
        out["features"][k] = {"n": s["n"], "ai": round(acc_ai, 2), "audio": round(acc_au, 2), "winner": winner}
    return out


def _close(feature, a, b) -> bool:
    if a is None or b is None:
        return False
    if feature in ("energy", "danceability"):
        try:
            return abs(int(a) - int(b)) <= 1
        except (TypeError, ValueError):
            return False
    if feature == "vocals":
        # « quelques voix » est compatible avec les deux extrêmes voisins
        return a == b or "sparse" in (a, b)
    return a == b


def fuse(f: dict, meta: dict, ai: dict, overrides: dict, audio: dict, calib: dict, params: dict):
    """Applique l'audio sur les caractéristiques qu'il entend, en place.
    meta[k] reçoit audio_value et, quand l'audio l'emporte, source « audio »."""
    a = (audio or {}).get("a") or {}
    if not a:
        return
    pa = params.get("audio") or {}
    conf_map = params["confidence"]
    ai_conf = conf_map.get((ai or {}).get("confidence", "medium"), 0.6)
    unknown = not (ai or {}).get("known", True)
    doubtful = unknown or ai_conf <= conf_map["low"]
    feats = (calib or {}).get("features") or {}
    used = False
    for k in AUDIO_FEATURES:
        if k not in a:
            continue
        if meta is not None and k in meta:
            meta[k]["audio_value"] = a[k]
        if overrides.get(k):
            continue  # ta correction prime
        aiv = (ai or {}).get(k)
        if k == "energy" and isinstance(aiv, int) and not doubtful and not _close(k, aiv, a[k]):
            # Énergie en désaccord net : la moyenne des deux tombe juste à un
            # cran près sur tes 17 réponses (l'un ou l'autre seul : 11 et 13).
            # Si l'IA ne connaît pas le titre, l'écoute seule (plus bas).
            f[k] = round((aiv + a[k]) / 2 + 0.01)
            used = True
            if meta is not None and k in meta:
                meta[k].update(value=f[k], source="audio", confidence=round(pa.get("confidence", 0.7), 2))
            continue
        winner = (feats.get(k) or {}).get("winner")
        if aiv is None:
            take = True
        elif _close(k, aiv, a[k]) and k != "tempo":
            take = False  # d'accord (à un cran près) : on garde la finesse de l'IA
        elif winner:
            take = winner == "audio"
        else:
            take = doubtful
        if take:
            f[k] = a[k]
            used = True
            if meta is not None and k in meta:
                acc = (feats.get(k) or {}).get("audio") if winner == "audio" else None
                meta[k].update(value=a[k], source="audio",
                               confidence=round(acc or pa.get("confidence", 0.7), 2))
    if used and unknown:
        # L'IA ne connaissait pas le titre : ce qu'on en entend rend le
        # classement moins incertain (le genre reste celui de l'IA)
        f["_confidence"] = max(f.get("_confidence", 0.4), pa.get("unknown_floor", 0.5))
    f["_audio"] = True


# ------------------------------------------------------------ désaccords
def disagreements(ai: dict, a: dict) -> list:
    """→ [(feature, ai_value, audio_value, force ∈ ]0,1])] pour les
    contradictions nettes : énergie à 2 crans ou plus, chanté contre
    instrumental, dansant contre pas dansant."""
    out = []
    if not ai or not a:
        return out
    e1, e2 = ai.get("energy"), a.get("energy")
    if isinstance(e1, int) and isinstance(e2, int) and abs(e1 - e2) >= 2:
        out.append(("energy", e1, e2, min(1.0, abs(e1 - e2) / 3)))
    v1, v2 = ai.get("vocals"), a.get("vocals")
    if {v1, v2} == {"instrumental", "vocal"}:
        out.append(("vocals", v1, v2, 1.0))
    d1, d2 = ai.get("danceability"), a.get("danceability")
    if isinstance(d1, int) and isinstance(d2, int) and ((d1 >= 4 and d2 <= 2) or (d1 <= 2 and d2 >= 4)):
        out.append(("danceability", d1, d2, min(1.0, abs(d1 - d2) / 3)))
    return out
