"""Analyse audio Essentia des titres Musester → table audio_analysis.

À lancer hors du serveur (Render n'a ni la mémoire ni TensorFlow) : sur ton
PC, ou par la tâche planifiée GitHub (.github/workflows/audio.yml).
Incrémental : seuls les titres pas encore analysés le sont (likés d'abord,
puis découvertes et titres souvent écoutés). Un titre sans extrait est
retenté au bout de 30 jours.

    pip install essentia-tensorflow numpy psycopg2-binary
    sh tools/essentia/models.sh models
    DATABASE_URL=… ESSENTIA_MODELS=models python tools/essentia/analyze.py [--limit 400] [--retry]

Sans DATABASE_URL, travaille sur la base SQLite locale (api/musester.db).

Extrait : Deezer par ISRC (le plus fiable : même enregistrement), sinon
recherche Deezer, sinon iTunes. Mesures : voix/instrumental, dansant,
4 humeurs (heureux, triste, agressif, détendu), éveil/valence (DEAM), BPM ;
empreinte discogs-effnet (1280 dims) réduite à 64 par projection aléatoire
fixe (graine 42 : ne pas changer sans tout réanalyser).
"""
import argparse
import json
import os
import sys
import tempfile
import time
import unicodedata
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "api"))
from db import fetchall, execute  # noqa: E402
from schema import init_schema  # noqa: E402

MODEL = "essentia-effnet-1"
EMB_DIMS = 64
RETRY_DAYS = 30
HEADS = {"mood_happy": "happy", "mood_sad": "sad", "mood_aggressive": "aggressive",
         "mood_relaxed": "relaxed", "danceability": "danceable", "voice_instrumental": "instrumental"}


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return "".join(c for c in s if c.isalnum() or c == " ").strip()


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "musester-audio/1.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


# ------------------------------------------------------------ trouver l'extrait
def find_preview(t):
    """→ (source, source_id, url) ou None."""
    if t["isrc"]:
        try:
            d = _get(f"https://api.deezer.com/track/isrc:{t['isrc']}")
            if d.get("preview"):
                return "deezer", str(d["id"]), d["preview"]
        except Exception:
            pass
    artist = (json.loads(t["artist_names"] or "[]") or [""])[0]
    title = t["name"].split(" - ")[0].split(" (")[0]
    na, nt = _norm(artist), _norm(title)
    try:
        q = urllib.parse.quote(f'artist:"{artist}" track:"{title}"')
        for d in (_get(f"https://api.deezer.com/search?q={q}&limit=5").get("data") or []):
            if d.get("preview") and _norm(d["artist"]["name"]) == na and nt in _norm(d["title"]):
                return "deezer", str(d["id"]), d["preview"]
    except Exception:
        pass
    try:
        q = urllib.parse.quote(f"{artist} {title}")
        for d in (_get(f"https://itunes.apple.com/search?term={q}&entity=song&limit=8&country=FR").get("results") or []):
            if d.get("previewUrl") and _norm(d.get("artistName")) == na and nt in _norm(d.get("trackName")):
                return "itunes", str(d.get("trackId")), d["previewUrl"]
    except Exception:
        pass
    return None


def fetch(t, tmp):
    """Recherche + téléchargement (en parallèle du calcul)."""
    p = find_preview(t)
    if not p:
        return t, None, None
    path = os.path.join(tmp, f"{t['id']}.mp3")
    try:
        req = urllib.request.Request(p[2], headers={"User-Agent": "musester-audio/1.0"})
        with urllib.request.urlopen(req, timeout=20) as r, open(path, "wb") as f:
            f.write(r.read())
        return t, p, path
    except Exception:
        return t, p, None


# ------------------------------------------------------------ modèles
class Analyzer:
    def __init__(self, m):
        import essentia
        essentia.log.warningActive = False
        import essentia.standard as es
        self.es = es
        self.effnet = es.TensorflowPredictEffnetDiscogs(graphFilename=f"{m}/discogs-effnet-bs64-1.pb",
                                                        output="PartitionedCall:1")
        self.musicnn = es.TensorflowPredictMusiCNN(graphFilename=f"{m}/msd-musicnn-1.pb", output="model/dense/BiasAdd")
        self.deam = es.TensorflowPredict2D(graphFilename=f"{m}/deam-msd-musicnn-2.pb", output="model/Identity")
        self.heads = {}
        for h, pos in HEADS.items():
            classes = json.load(open(f"{m}/{h}.json"))["classes"]
            self.heads[h] = (es.TensorflowPredict2D(graphFilename=f"{m}/{h}-discogs-effnet-1.pb",
                                                    output="model/Softmax"), classes.index(pos))
        self.rhythm = es.RhythmExtractor2013(method="multifeature")
        self.proj = np.random.default_rng(42).standard_normal((1280, EMB_DIMS)) / np.sqrt(EMB_DIMS)

    def run(self, path):
        es = self.es
        a16 = es.MonoLoader(filename=path, sampleRate=16000, resampleQuality=4)()
        a44 = es.MonoLoader(filename=path, sampleRate=44100)()
        if len(a16) < 16000 * 8:
            raise ValueError("extrait trop court")
        emb = self.effnet(a16)
        raw = {HEADS[h]: round(float(model(emb).mean(axis=0)[i]), 4) for h, (model, i) in self.heads.items()}
        av = self.deam(self.musicnn(a16)).mean(axis=0)
        raw["valence"], raw["arousal"] = round(float(av[0]), 3), round(float(av[1]), 3)
        bpm, _, conf, _, _ = self.rhythm(a44)
        raw["bpm"], raw["bpm_conf"] = round(float(bpm), 1), round(float(conf), 2)
        vec = (emb.mean(axis=0) @ self.proj).round(4).tolist()
        return raw, vec


# ------------------------------------------------------------ titres à analyser
NEW_USER_COVER = 0.7  # part de la bibliothèque analysée sous laquelle un compte passe en premier


def candidates(retry):
    cutoff = (datetime.now(timezone.utc) - timedelta(days=RETRY_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    done = set()
    for r in fetchall("SELECT track_id, status, analyzed_at FROM audio_analysis"):
        # déjà analysé, ou essai récent sans extrait (sauf --retry)
        if r["status"] == "ok" or (not retry and r["analyzed_at"] >= cutoff):
            done.add(r["track_id"])
    rows = fetchall("""
        SELECT t.id, t.name, t.artist_names, t.isrc, MIN(x.prio) AS prio, MAX(x.at) AS at FROM tracks t JOIN (
            SELECT track_id, 0 AS prio, added_at AS at FROM library WHERE removed_at IS NULL
            UNION ALL SELECT track_id, 1, added_at FROM discovery WHERE status = 'active'
            UNION ALL SELECT track_id, 2, MAX(played_at) FROM plays GROUP BY track_id HAVING COUNT(*) >= 3
        ) x ON x.track_id = t.id
        GROUP BY t.id, t.name, t.artist_names, t.isrc""")
    rows = [r for r in rows if r["id"] not in done]
    # Nouveaux comptes d'abord (5.36) : la bibliothèque d'un compte encore peu
    # analysé passe avant tout le reste, le moins couvert en premier (sans
    # empreinte audio, ses playlists se jugent sur la seule fiche IA)
    cover = {}
    for r in fetchall("""SELECT l.user_id, COUNT(*) AS n,
                                SUM(CASE WHEN a.status = 'ok' THEN 1 ELSE 0 END) AS ok
                         FROM library l LEFT JOIN audio_analysis a ON a.track_id = l.track_id
                         WHERE l.removed_at IS NULL GROUP BY l.user_id"""):
        if r["n"]:
            cover[r["user_id"]] = (r["ok"] or 0) / r["n"]
    fresh = {}
    for r in fetchall("SELECT user_id, track_id FROM library WHERE removed_at IS NULL"):
        c = cover.get(r["user_id"], 1)
        if c < NEW_USER_COVER:
            fresh[r["track_id"]] = min(fresh.get(r["track_id"], 1), c)
    for r in rows:
        if r["id"] in fresh:
            r["prio"] = -1 + fresh[r["id"]] / 2
    rows.sort(key=lambda r: (r["prio"], -(datetime.fromisoformat((r["at"] or "1970-01-01T00:00:00Z")
                                                                 .replace("Z", "+00:00")).timestamp())))
    return rows


def save(tid, status, prev=None, raw=None, vec=None):
    execute("""INSERT INTO audio_analysis (track_id, status, source, source_id, preview_url, features, embedding,
                                           model, analyzed_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (track_id) DO UPDATE SET status = excluded.status, source = excluded.source,
               source_id = excluded.source_id, preview_url = excluded.preview_url, features = excluded.features,
               embedding = excluded.embedding, model = excluded.model, analyzed_at = excluded.analyzed_at""",
            (tid, status, prev[0] if prev else None, prev[1] if prev else None, prev[2] if prev else None,
             json.dumps(raw) if raw else None, json.dumps(vec) if vec else None, MODEL, now_iso()))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="0 = tout")
    ap.add_argument("--retry", action="store_true", help="retenter tout de suite les titres sans extrait")
    ap.add_argument("--models", default=os.environ.get("ESSENTIA_MODELS", "models"))
    a = ap.parse_args()
    init_schema()
    todo = candidates(a.retry)
    if a.limit:
        todo = todo[:a.limit]
    print(f"{len(todo)} titres à analyser", flush=True)
    if not todo:
        return
    an = Analyzer(a.models)
    n = {"ok": 0, "nopreview": 0, "error": 0}
    t0 = time.time()
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(4) as pool:
        for i, (t, prev, path) in enumerate(pool.map(lambda t: fetch(t, tmp), todo), 1):
            if not prev or not path:
                save(t["id"], "nopreview" if not prev else "error", prev)
                n["nopreview" if not prev else "error"] += 1
            else:
                try:
                    raw, vec = an.run(path)
                    save(t["id"], "ok", prev, raw, vec)
                    n["ok"] += 1
                except Exception as e:
                    print("  erreur", t["name"], e, flush=True)
                    save(t["id"], "error", prev)
                    n["error"] += 1
                finally:
                    try:
                        os.remove(path)
                    except OSError:
                        pass
            if i % 25 == 0 or i == len(todo):
                el = time.time() - t0
                print(f"{i}/{len(todo)} {n}  {el / i:.1f} s/titre", flush=True)
    print("terminé", n, flush=True)


if __name__ == "__main__":
    main()
