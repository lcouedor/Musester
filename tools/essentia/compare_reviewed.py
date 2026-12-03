"""Comparer l'IA et Essentia sur tes fiches vérifiées à la main (Neon).

Vérité terrain = tes corrections humaines (feature_overrides, source
human/consolidated) sur les titres de track_reviews. Pour chaque
caractéristique corrigée : l'IA s'était-elle trompée, et Essentia
aurait-il eu juste ? Lecture seule : rien n'est écrit en base.

    DATABASE_URL=… ESSENTIA_MODELS=models python tools/essentia/compare_reviewed.py [limite]

Nécessite essentia-tensorflow, numpy, psycopg2-binary (pas dans l'API).
"""
import json, os, sys, tempfile, time, urllib.request

import numpy as np
import psycopg2, psycopg2.extras
import essentia
essentia.log.warningActive = False
import essentia.standard as es

M = os.environ.get("ESSENTIA_MODELS", "models")
LIMIT = int(sys.argv[1]) if len(sys.argv) > 1 else 80
POS = {"mood_happy": "happy", "mood_sad": "sad", "mood_aggressive": "aggressive", "mood_relaxed": "relaxed",
       "danceability": "danceable", "voice_instrumental": "instrumental"}

conn = psycopg2.connect(os.environ["DATABASE_URL"], cursor_factory=psycopg2.extras.RealDictCursor)
cur = conn.cursor()
cur.execute("""SELECT r.user_id, r.track_id, t.name, t.artist_names, e.deezer_id, a.data AS ai
               FROM track_reviews r JOIN tracks t ON t.id = r.track_id
               JOIN track_ai a ON a.track_id = r.track_id
               LEFT JOIN track_enrich e ON e.track_id = r.track_id
               WHERE e.deezer_id IS NOT NULL ORDER BY r.reviewed_at DESC LIMIT %s""", (LIMIT,))
rows = cur.fetchall()
cur.execute("""SELECT user_id, track_id, feature, value FROM feature_overrides
               WHERE source IN ('human', 'consolidated')""")
human = {}
for o in cur.fetchall():
    human.setdefault((o["user_id"], o["track_id"]), {})[o["feature"]] = json.loads(o["value"])
print(f"{len(rows)} fiches vérifiées avec un identifiant Deezer")

emb_model = es.TensorflowPredictEffnetDiscogs(graphFilename=f"{M}/discogs-effnet-bs64-1.pb", output="PartitionedCall:1")
musicnn = es.TensorflowPredictMusiCNN(graphFilename=f"{M}/msd-musicnn-1.pb", output="model/dense/BiasAdd")
deam = es.TensorflowPredict2D(graphFilename=f"{M}/deam-msd-musicnn-2.pb", output="model/Identity")
heads = {h: (es.TensorflowPredict2D(graphFilename=f"{M}/{h}-discogs-effnet-1.pb", output="model/Softmax"),
             json.load(open(f"{M}/{h}.json"))["classes"]) for h in POS}


def analyze(deezer_id):
    with urllib.request.urlopen(f"https://api.deezer.com/track/{deezer_id}", timeout=15) as r:
        d = json.load(r)
    if not d.get("preview"):
        return None
    with tempfile.NamedTemporaryFile(suffix=".mp3") as f:
        urllib.request.urlretrieve(d["preview"], f.name)
        a16 = es.MonoLoader(filename=f.name, sampleRate=16000, resampleQuality=4)()
    emb = emb_model(a16)
    out = {}
    for h, (m, classes) in heads.items():
        out[h] = float(m(emb).mean(axis=0)[classes.index(POS[h])])
    v, ar = deam(musicnn(a16)).mean(axis=0)
    out.update(valence=float(v), arousal=float(ar), bpm_deezer=d.get("bpm"))
    return out


# Essentia → échelles de Musester (approximations à calibrer)
def to_ours(x):
    return {
        "vocals": "instrumental" if x["voice_instrumental"] >= 0.5 else "vocal",
        "danceability": int(np.clip(round(1 + 4 * x["danceability"]), 1, 5)),
        "energy": int(np.clip(round(1 + 4 * (x["arousal"] - 1) / 8), 1, 5)),
        "valence": int(np.clip(round(1 + 4 * (x["valence"] - 1) / 8), 1, 5)),
        "heaviness": int(np.clip(round(1 + 4 * x["mood_aggressive"]), 1, 5)),
    }


def close(feature, a, b):
    if a is None or b is None:
        return None
    if feature == "vocals":
        return (a == "instrumental") == (b == "instrumental")
    return abs(int(a) - int(b)) <= 1


stats, t0, n = {}, time.time(), 0
for r in rows:
    corr = human.get((r["user_id"], r["track_id"]), {})
    feats = [f for f in ("vocals", "danceability", "energy", "valence", "heaviness") if f in corr]
    if not feats:
        continue
    try:
        x = analyze(r["deezer_id"])
    except Exception as e:
        print("skip", r["name"], e)
        continue
    if not x:
        continue
    n += 1
    ours, ai = to_ours(x), json.loads(r["ai"])
    for f in feats:
        s = stats.setdefault(f, {"n": 0, "ai_ok": 0, "essentia_ok": 0})
        s["n"] += 1
        s["ai_ok"] += bool(close(f, ai.get(f), corr[f]))
        s["essentia_ok"] += bool(close(f, ours[f], corr[f]))
print(f"\n{n} titres analysés en {time.time() - t0:.0f} s\n")
print("caractéristique | corrections | IA juste (±1) | Essentia juste (±1)")
for f, s in stats.items():
    print(f"{f:14} | {s['n']:11} | {s['ai_ok']:13} | {s['essentia_ok']}")
json.dump(stats, open("essentia_vs_ai.json", "w"), indent=1)
