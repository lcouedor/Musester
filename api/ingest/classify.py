"""Enrichissement (Deezer + paroles lrclib) puis classification IA des morceaux.

L'IA ne fait QUE classer dans le vocabulaire fixe (engine/vocab.py) ; elle ne
décide jamais d'une playlist. Les signaux mesurés (genres Deezer de l'album,
BPM réel quand connu, genres Spotify de l'artiste, paroles réelles / instrumental confirmé, langue
détectée) lui sont fournis pour ancrer sa réponse dans autre chose que sa
mémoire.
"""
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed

import config
from db import fetchall, executemany
from engine.vocab import FAMILY_LIST, MOODS, TEMPOS, VOCALS, TEXTURES, CONTEXT_LIST
from services import deezer, llm
from services.lyrics import get_lyrics, detect_language
from util import jloads, jdumps, now_iso, norm, norm_title

logger = logging.getLogger(__name__)

LYRICS_EXCERPT = 300


# ------------------------------------------------------------ candidates
def _heard_since() -> str:
    from datetime import datetime, timezone, timedelta
    from engine.data import HEARD_DAYS
    return (datetime.now(timezone.utc) - timedelta(days=HEARD_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")


def pending_tracks(user_id: str, kind: str, limit: int = 5000) -> list:
    """Morceaux de la bibliothèque (likes), du pool de découverte, puis
    écoutés souvent sans like (≥ 3 fois en 18 mois), qui manquent
    d'enrichissement (kind='enrich') ou de classification ('ai')."""
    table, cond = ("track_enrich", "e.track_id IS NULL") if kind == "enrich" else \
                  ("track_ai", f"(e.track_id IS NULL OR e.version < {config.CLASSIFIER_VERSION})")
    rows = fetchall(f"""
        SELECT t.id, t.name, t.artist_ids, t.artist_names, t.album_name, t.release_date, t.duration_ms, t.isrc, 0 AS pri
        FROM library l JOIN tracks t ON t.id = l.track_id
        LEFT JOIN {table} e ON e.track_id = t.id
        WHERE l.user_id = ? AND l.removed_at IS NULL AND {cond}
        UNION ALL
        SELECT t.id, t.name, t.artist_ids, t.artist_names, t.album_name, t.release_date, t.duration_ms, t.isrc, 1 AS pri
        FROM discovery d JOIN tracks t ON t.id = d.track_id
        LEFT JOIN {table} e ON e.track_id = t.id
        WHERE d.user_id = ? AND d.status = 'active' AND {cond}
        UNION ALL
        SELECT t.id, t.name, t.artist_ids, t.artist_names, t.album_name, t.release_date, t.duration_ms, t.isrc, 2 AS pri
        FROM tracks t LEFT JOIN {table} e ON e.track_id = t.id
        WHERE {cond} AND t.id IN (SELECT track_id FROM plays WHERE user_id = ? AND played_at >= ?
                                  AND (ms_played IS NULL OR ms_played >= 30000)
                                  GROUP BY track_id HAVING COUNT(*) >= 3)
    """, (user_id, user_id, user_id, _heard_since()))
    seen, out = set(), []
    for r in sorted(rows, key=lambda r: r["pri"]):
        if r["id"] in seen:
            continue
        seen.add(r["id"])
        r["artist_names"] = jloads(r["artist_names"], [])
        r["artist_ids"] = jloads(r["artist_ids"], [])
        out.append(r)
    return out[:limit]


# ------------------------------------------------------------ enrichment
def _deezer_match(t: dict):
    d = deezer.track_by_isrc(t.get("isrc"))
    if d and d.get("id"):
        return d
    artist = (t["artist_names"] or ["?"])[0]
    for c in deezer.search_track(artist, t["name"]):
        if norm(c.get("artist", {}).get("name")) == norm(artist) and norm_title(c.get("title")) == norm_title(t["name"]):
            return deezer.track(c["id"]) or c
    return None


def _enrich_one(t: dict) -> tuple:
    artist = (t["artist_names"] or ["?"])[0]
    dz = _deezer_match(t) or {}
    genres = deezer.album_genres((dz.get("album") or {}).get("id")) if dz else []
    bpm = dz.get("bpm") if dz.get("bpm") and dz["bpm"] > 30 else None  # 0 = inconnu, jamais inventé
    ly = get_lyrics(artist, t["name"], t.get("album_name"), int((t.get("duration_ms") or 0) / 1000) or None)
    text = ly["text"]
    lang = detect_language(text) if text else None
    excerpt = _excerpt(text) if text else None
    instr = 1 if ly["instrumental"] else (0 if ly["found"] else None)
    dz_artist = (dz.get("artist") or {}).get("id")
    return (t["id"], str(dz["id"]) if dz.get("id") else None, str(dz_artist) if dz_artist else None,
            jdumps(genres), dz.get("rank"), bpm, dz.get("gain"), excerpt, lang, instr, now_iso(),
            None if ly.get("error") else now_iso(), (t["artist_ids"] or [None])[0])


def enrich(tracks: list, job=None, workers: int = 8) -> int:
    if not tracks:
        return 0
    done, buf = 0, []
    sql = """INSERT INTO track_enrich (track_id, deezer_id, deezer_artist_id, genres, rank, bpm, gain,
                                      lyrics, language, instrumental, fetched_at, lyrics_at)
             VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (track_id) DO UPDATE SET
             deezer_id = excluded.deezer_id, deezer_artist_id = excluded.deezer_artist_id,
             genres = excluded.genres, rank = excluded.rank, bpm = excluded.bpm, gain = excluded.gain,
             lyrics = excluded.lyrics, language = excluded.language, instrumental = excluded.instrumental,
             lyrics_at = excluded.lyrics_at,
             fetched_at = excluded.fetched_at"""

    def write(rows):
        executemany(sql, [r[:-1] for r in rows])
        # Identifiant Deezer de l'artiste principal, utile à la découverte
        executemany("UPDATE artists SET deezer_id = ? WHERE id = ? AND deezer_id IS NULL",
                    [(r[2], r[-1]) for r in rows if r[2] and r[-1]])
    with ThreadPoolExecutor(workers) as ex:
        futs = [ex.submit(_enrich_one, t) for t in tracks]
        for f in as_completed(futs):
            try:
                buf.append(f.result())
            except Exception as e:
                logger.warning("enrich failed: %s", e)
            done += 1
            if len(buf) >= 25:
                write(buf)
                buf = []
                if job:
                    job.check_cancel()
                    job.update(f"Analyse des morceaux (Deezer, paroles) : {done}/{len(tracks)}",
                               {"step": "enrich", "done": done, "total": len(tracks)})
    write(buf)
    return done


def _excerpt(text: str) -> str:
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    return " / ".join(lines)[:LYRICS_EXCERPT]


def retry_lyrics(limit: int = 30) -> dict:
    """Paroles manquées : lrclib n'avait pas répondu (il coupe souvent sous
    la charge), ou le titre portait un « feat. » / « from … » qu'il ne
    connaît pas. Nouvel essai, un titre à la fois ; un titre introuvable est
    retenté au bout de 60 jours. Les titres qui y gagnent sont reclassés."""
    from datetime import datetime, timezone, timedelta
    cutoff = (datetime.now(timezone.utc) - timedelta(days=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = fetchall("""SELECT t.id, t.name, t.artist_ids, t.artist_names, t.album_name, t.release_date,
                              t.duration_ms, t.isrc
                       FROM track_enrich e JOIN tracks t ON t.id = e.track_id
                       WHERE e.lyrics IS NULL AND e.instrumental IS NULL
                       AND (e.lyrics_at IS NULL OR e.lyrics_at < ?)
                       ORDER BY e.fetched_at DESC LIMIT ?""", (cutoff, limit))
    gained, done = [], 0
    for r in rows:
        r["artist_names"] = jloads(r["artist_names"], [])
        r["artist_ids"] = jloads(r["artist_ids"], [])
        ly = get_lyrics((r["artist_names"] or ["?"])[0], r["name"], r.get("album_name"),
                        int((r.get("duration_ms") or 0) / 1000) or None)
        if ly.get("error"):
            continue
        done += 1
        text = ly["text"]
        executemany("""UPDATE track_enrich SET lyrics = ?, language = ?, instrumental = ?, lyrics_at = ?
                       WHERE track_id = ?""",
                    [(_excerpt(text) if text else None, detect_language(text) if text else None,
                      1 if ly["instrumental"] else (0 if ly["found"] else None), now_iso(), r["id"])])
        if ly["found"]:
            gained.append(r)
    if gained:
        classify(gained)
    return {"tried": len(rows), "answered": done, "gained": len(gained)}


# --------------------------------------------------------- classification
SYSTEM = """You are an expert music analyst. You classify songs so that a deterministic algorithm can build context-aware playlists (work, driving, sport, relaxing, guests...). Use your knowledge of each song AND the measured signals given (Deezer album genres, measured BPM when known, Spotify artist genres, real lyrics excerpt, "INSTRUMENTAL" flag from a lyrics database, detected sung language). Measured signals beat vague memory. Judge each song on its own; ignore the other songs in the list.

Fields:
- family: main musical family, one of the allowed values. family2: secondary family or "none".
- subgenre: short precise label (max 3 words), e.g. "symphonic metal", "french rap", "post-rock".
- energy 1-5: perceived intensity/drive (1 = very calm, ambient; 3 = moderate; 5 = maximal, e.g. metalcore, hard EDM drop).
- valence 1-5: emotional brightness (1 = dark/sad, 5 = joyful/euphoric).
- heaviness 1-5: distortion/aggressiveness (1 = soft, 3 = rock, 5 = extreme metal).
- tempo: perceived pace slow/mid/fast (approximate, not a BPM claim).
- vocals: instrumental / sparse (few vocals, choirs, vocalise) / vocal.
- lyrics_focus 0-2: how much the words matter to the listening (0 none, 1 present but background, 2 central: storytelling, rap, chanson à texte).
- texture: acoustic / electric / electronic / orchestral / mixed.
- danceability 1-5.
- moods: 1 to 3 values from the allowed list.
- contexts: suitability 0-3 for each listening context (0 = wrong there, 1 = possible, 2 = good, 3 = ideal):
  focus = working/concentration (needs low distraction: instrumental or unobtrusive vocals, steady), drive = car driving (catchy, rhythmic, sing-along ok), workout = sport (high energy, driving beat), chill = evening relaxation, social = background with guests (pleasant, not aggressive, not too niche), party = dancing/party, commute = public transport/walking, morning = waking up/getting ready.
- known: true if you actually know this specific recording, false if you infer from signals only.
- confidence: high / medium / low for the whole classification."""

_ITEM = {
    "type": "object",
    "properties": {
        "i": {"type": "integer"},
        "known": {"type": "boolean"},
        "family": {"type": "string", "enum": FAMILY_LIST},
        "family2": {"type": "string", "enum": FAMILY_LIST + ["none"]},
        "subgenre": {"type": "string"},
        "energy": {"type": "integer", "enum": [1, 2, 3, 4, 5]},
        "valence": {"type": "integer", "enum": [1, 2, 3, 4, 5]},
        "heaviness": {"type": "integer", "enum": [1, 2, 3, 4, 5]},
        "tempo": {"type": "string", "enum": TEMPOS},
        "vocals": {"type": "string", "enum": VOCALS},
        "lyrics_focus": {"type": "integer", "enum": [0, 1, 2]},
        "texture": {"type": "string", "enum": TEXTURES},
        "danceability": {"type": "integer", "enum": [1, 2, 3, 4, 5]},
        "moods": {"type": "array", "items": {"type": "string", "enum": MOODS}},
        "contexts": {
            "type": "object",
            "properties": {c: {"type": "integer", "enum": [0, 1, 2, 3]} for c in CONTEXT_LIST},
            "required": CONTEXT_LIST, "additionalProperties": False,
        },
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
    },
    "required": ["i", "known", "family", "family2", "subgenre", "energy", "valence", "heaviness", "tempo",
                 "vocals", "lyrics_focus", "texture", "danceability", "moods", "contexts", "confidence"],
    "additionalProperties": False,
}
SCHEMA = {"type": "object", "properties": {"songs": {"type": "array", "items": _ITEM}},
          "required": ["songs"], "additionalProperties": False}


def _line(i: int, t: dict, enr: dict, genres: list) -> str:
    year = (t.get("release_date") or "")[:4]
    parts = [f'{i}. "{t["name"]}" — {", ".join(t["artist_names"][:3])}']
    if t.get("album_name"):
        parts.append(f"album: {t['album_name']}" + (f" ({year})" if year else ""))
    if genres:
        parts.append("artist genres: " + ", ".join(genres[:4]))
    dz_genres = jloads(enr.get("genres"), []) if enr else []
    if dz_genres:
        parts.append("deezer album genres: " + ", ".join(dz_genres[:3]))
    tags = jloads(enr.get("tags"), []) if enr else []
    if tags:
        parts.append("listener tags: " + ", ".join(tags[:6]))
    if enr and enr.get("bpm"):
        parts.append(f"measured bpm: {round(enr['bpm'])}")
    if enr:
        if enr.get("instrumental") == 1:
            parts.append("INSTRUMENTAL")
        elif enr.get("lyrics"):
            parts.append(f"lang={enr.get('language') or '?'} lyrics: \"{enr['lyrics'][:200]}\"")
    return " | ".join(parts)


def _context_data(tracks: list) -> tuple:
    ids = [t["id"] for t in tracks]
    enr, genres = {}, {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        ph = ",".join("?" * len(chunk))
        for r in fetchall(f"SELECT * FROM track_enrich WHERE track_id IN ({ph})", chunk):
            enr[r["track_id"]] = r
    aids = list({a for t in tracks for a in t["artist_ids"][:2]})
    for i in range(0, len(aids), 500):
        chunk = aids[i:i + 500]
        ph = ",".join("?" * len(chunk))
        for r in fetchall(f"SELECT id, genres FROM artists WHERE id IN ({ph})", chunk):
            genres[r["id"]] = jloads(r["genres"], [])
    return enr, genres


def _classify_batch(batch: list, enr: dict, genres: dict) -> list:
    lines = []
    for i, t in enumerate(batch):
        g = []
        for a in t["artist_ids"][:2]:
            g += [x for x in genres.get(a, []) if x not in g]
        lines.append(_line(i, t, enr.get(t["id"]), g))
    out = llm.structured(config.MODEL_CLASSIFY, SYSTEM, "Classify these songs:\n" + "\n".join(lines),
                         SCHEMA, name="songs")
    now = now_iso()
    rows = []
    for s in out.get("songs", []):
        i = s.pop("i", None)
        if not isinstance(i, int) or not 0 <= i < len(batch):
            continue
        s["moods"] = s.get("moods", [])[:3]
        rows.append((batch[i]["id"], jdumps(s), config.MODEL_CLASSIFY, config.CLASSIFIER_VERSION, now))
    return rows


def classify(tracks: list, job=None) -> int:
    if not tracks:
        return 0
    enr, genres = _context_data(tracks)
    B = config.CLASSIFY_BATCH
    batches = [tracks[i:i + B] for i in range(0, len(tracks), B)]
    sql = """INSERT INTO track_ai (track_id, data, model, version, classified_at) VALUES (?, ?, ?, ?, ?)
             ON CONFLICT (track_id) DO UPDATE SET data = excluded.data, model = excluded.model,
             version = excluded.version, classified_at = excluded.classified_at"""
    done = 0
    with ThreadPoolExecutor(config.CLASSIFY_WORKERS) as ex:
        futs = [ex.submit(_classify_batch, b, enr, genres) for b in batches]
        for f in as_completed(futs):
            try:
                rows = f.result()
                executemany(sql, rows)
                done += len(rows)
            except Exception as e:
                logger.warning("classify batch failed: %s", e)
            if job:
                job.check_cancel()
                job.update(f"Classification IA : {done}/{len(tracks)}",
                           {"step": "classify", "done": done, "total": len(tracks)})
    return done
