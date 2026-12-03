"""Prototype Essentia : 50 titres connus, extraits Deezer 30 s.
Étiquettes attendues (jugement « humain/IA ») : inst = instrumental (1/0),
mood ∈ happy/sad/aggressive/relaxed (dominante), dance = dansant (1/0)."""
import json, os, sys, time, urllib.parse, urllib.request
import numpy as np
import essentia
essentia.log.warningActive = False
import essentia.standard as es

M = os.environ.get("ESSENTIA_MODELS", os.path.dirname(os.path.abspath(__file__)))
TRACKS = [  # artiste, titre, inst, mood, dance
 ("Hans Zimmer","Time",1,"relaxed",0),("Hans Zimmer","Cornfield Chase",1,"relaxed",0),
 ("Ludovico Einaudi","Nuvole Bianche",1,"relaxed",0),("Ludovico Einaudi","Experience",1,"relaxed",0),
 ("Max Richter","On the Nature of Daylight",1,"sad",0),("Erik Satie","Gymnopédie No.1",1,"relaxed",0),
 ("Brian Eno","An Ending (Ascent)",1,"relaxed",0),("Nils Frahm","Says",1,"relaxed",0),
 ("Two Steps From Hell","Heart of Courage",1,"aggressive",0),("Koji Kondo","Super Mario Bros. Theme",1,"happy",0),
 ("Daft Punk","Contact",1,"aggressive",1),("Justice","Genesis",1,"aggressive",1),
 ("Metallica","Master of Puppets",0,"aggressive",0),("Slayer","Raining Blood",0,"aggressive",0),
 ("Rage Against the Machine","Killing in the Name",0,"aggressive",0),("System Of A Down","Chop Suey!",0,"aggressive",0),
 ("Slipknot","Duality",0,"aggressive",0),("Electric Callboy","Hypa Hypa",0,"aggressive",1),
 ("Linkin Park","Faint",0,"aggressive",0),("Ghost","Square Hammer",0,"aggressive",0),
 ("Pharrell Williams","Happy",0,"happy",1),("Katrina & The Waves","Walking on Sunshine",0,"happy",1),
 ("Daft Punk","One More Time",0,"happy",1),("Earth, Wind & Fire","September",0,"happy",1),
 ("Mark Ronson","Uptown Funk",0,"happy",1),("ABBA","Dancing Queen",0,"happy",1),
 ("Dua Lipa","Levitating",0,"happy",1),("Bee Gees","Stayin' Alive",0,"happy",1),
 ("Stromae","Alors on danse",0,"sad",1),("Daft Punk","Get Lucky",0,"happy",1),
 ("Adele","Someone Like You",0,"sad",0),("Billie Eilish","when the party's over",0,"sad",0),
 ("Johnny Cash","Hurt",0,"sad",0),("Gary Jules","Mad World",0,"sad",0),
 ("Lewis Capaldi","Someone You Loved",0,"sad",0),("Radiohead","Exit Music (For a Film)",0,"sad",0),
 ("Jeff Buckley","Hallelujah",0,"sad",0),("Sinéad O'Connor","Nothing Compares 2 U",0,"sad",0),
 ("Norah Jones","Don't Know Why",0,"relaxed",0),("Jack Johnson","Banana Pancakes",0,"relaxed",0),
 ("Bon Iver","Holocene",0,"relaxed",0),("Iron & Wine","Such Great Heights",0,"relaxed",0),
 ("Angèle","Balance ton quoi",0,"happy",1),("Christine and the Queens","Tilted",0,"relaxed",1),
 ("Imagine Dragons","Believer",0,"aggressive",0),("Queen","Bohemian Rhapsody",0,"sad",0),
 ("Michael Jackson","Billie Jean",0,"happy",1),("Eminem","Lose Yourself",0,"aggressive",0),
 ("Kendrick Lamar","HUMBLE.",0,"aggressive",1),("Phoenix","Lisztomania",0,"happy",1),
]

def deezer(artist, title):
    q = urllib.parse.quote(f'artist:"{artist}" track:"{title}"')
    with urllib.request.urlopen(f"https://api.deezer.com/search?q={q}&limit=1", timeout=15) as r:
        d = json.load(r).get("data") or []
    return (d[0]["preview"], d[0].get("bpm"), d[0]["id"]) if d and d[0].get("preview") else (None, None, None)

def load(f):
    return json.load(open(os.path.join(M, f)))

emb_model = es.TensorflowPredictEffnetDiscogs(graphFilename=f"{M}/discogs-effnet-bs64-1.pb", output="PartitionedCall:1")
musicnn = es.TensorflowPredictMusiCNN(graphFilename=f"{M}/msd-musicnn-1.pb", output="model/dense/BiasAdd")
deam = es.TensorflowPredict2D(graphFilename=f"{M}/deam-msd-musicnn-2.pb", output="model/Identity")
heads = {h: (es.TensorflowPredict2D(graphFilename=f"{M}/{h}-discogs-effnet-1.pb", output="model/Softmax"), load(f"{h}.json")["classes"])
         for h in ("mood_happy", "mood_sad", "mood_aggressive", "mood_relaxed", "danceability", "voice_instrumental")}
rhythm, key = es.RhythmExtractor2013(method="multifeature"), es.KeyExtractor()

def prob(h, emb):
    model, classes = heads[h]
    p = model(emb).mean(axis=0)
    pos = {"mood_happy": "happy", "mood_sad": "sad", "mood_aggressive": "aggressive", "mood_relaxed": "relaxed",
           "danceability": "danceable", "voice_instrumental": "instrumental"}[h]
    return float(p[classes.index(pos)])

os.makedirs(f"{M}/previews", exist_ok=True)
res, t_dl, t_an = [], 0, []
for a, t, inst, mood, dance in TRACKS:
    t0 = time.time()
    try:
        url, dz_bpm, did = deezer(a, t)
    except Exception as e:
        url = None
    if not url:
        print("no preview:", a, t); continue
    path = f"{M}/previews/{did}.mp3"
    if not os.path.exists(path):
        urllib.request.urlretrieve(url, path)
    t_dl += time.time() - t0
    t1 = time.time()
    audio16 = es.MonoLoader(filename=path, sampleRate=16000, resampleQuality=4)()
    audio44 = es.MonoLoader(filename=path, sampleRate=44100)()
    emb = emb_model(audio16)
    bpm = rhythm(audio44)[0]
    k, scale, _ = key(audio44)
    av = deam(musicnn(audio16)).mean(axis=0)
    r = {"artist": a, "title": t, "exp": {"inst": inst, "mood": mood, "dance": dance},
         "bpm": round(float(bpm), 1), "bpm_deezer": dz_bpm, "key": f"{k} {scale}",
         **{h: round(prob(h, emb), 3) for h in heads},
         "valence": round(float(av[0]), 2), "arousal": round(float(av[1]), 2),
         "emb_dim": int(emb.shape[1]), "emb": emb.mean(axis=0).tolist()}
    t_an.append(time.time() - t1)
    res.append(r)
    print(f"{a[:18]:18} {t[:22]:22} inst={r['voice_instrumental']:.2f} hap={r['mood_happy']:.2f} sad={r['mood_sad']:.2f} agg={r['mood_aggressive']:.2f} rel={r['mood_relaxed']:.2f} dan={r['danceability']:.2f} bpm={r['bpm']} ({dz_bpm}) {t_an[-1]:.1f}s", flush=True)

json.dump(res, open(f"{M}/results.json", "w"))
# --- scores
n = len(res)
inst_ok = sum((r["voice_instrumental"] >= 0.5) == bool(r["exp"]["inst"]) for r in res)
dance_ok = sum((r["danceability"] >= 0.5) == bool(r["exp"]["dance"]) for r in res)
mood_ok = sum(max(("happy", "sad", "aggressive", "relaxed"), key=lambda m: r[f"mood_{m}"]) == r["exp"]["mood"] for r in res)
bpm_pairs = [(r["bpm"], r["bpm_deezer"]) for r in res if r["bpm_deezer"]]
bpm_agree = sum(abs(a - b) / b < 0.05 or abs(a * 2 - b) / b < 0.05 or abs(a / 2 - b) / b < 0.05 for a, b in bpm_pairs)
# embedding : un titre est-il plus proche de ceux de la même dominante ?
E = np.array([r["emb"] for r in res]); E = E / np.linalg.norm(E, axis=1, keepdims=True)
S = E @ E.T
nn_ok = 0
for i in range(n):
    s = S[i].copy(); s[i] = -1
    nn_ok += res[int(s.argmax())]["exp"]["mood"] == res[i]["exp"]["mood"]
summary = {"n": n, "instrumental": f"{inst_ok}/{n}", "danceable": f"{dance_ok}/{n}", "mood_dominant": f"{mood_ok}/{n}",
           "nearest_neighbour_same_mood": f"{nn_ok}/{n}", "bpm_vs_deezer(×½,×2 ok)": f"{bpm_agree}/{len(bpm_pairs)}",
           "analysis_s_per_track": round(sum(t_an) / len(t_an), 2), "download_s_total": round(t_dl, 1),
           "embedding_bytes_float32": res[0]["emb_dim"] * 4}
print(json.dumps(summary, indent=1))
json.dump(summary, open(f"{M}/summary.json", "w"), indent=1)
