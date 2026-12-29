"""Exploration nocturne de proche en proche (5.18).

Chaque nuit, pour chaque utilisateur : quelques artistes « d'ancrage » (ce que
tu écoutes et likes en ce moment, les découvertes que tu as gardées, et les
voisins trouvés les nuits précédentes que tu as écoutés) → leur radio
d'artiste Deezer → des titres candidats, notés dans crawl_candidates.

Tourne sur GitHub Actions parce que Deezer refuse les appels venant du
serveur (IP de datacenter). Le serveur reprend ensuite ces candidats dans la
journée (discovery.resolve_crawl) : il les retrouve sur Spotify et les ajoute
au pool ; l'IA les classe, Essentia les analyse la nuit suivante. Ainsi la
base de titres déjà calculés grandit sans attendre qu'on en ait besoin.

    DATABASE_URL=… python tools/crawl/crawl.py [--per-user 80] [--anchors 8]
"""
import argparse
import json
import os
import random
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "api"))
from db import fetchall, executemany, execute  # noqa: E402
from schema import init_schema  # noqa: E402

POOL_CAP = 4000          # garde-fou (5.61 : la limite utile est la réserve par scène, ingest/reserve.py)
ANCHOR_REST_DAYS = 10    # un ancrage déjà exploré se repose


def norm(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold()
    return re.sub(r"[\W_]+", " ", s).strip()


def norm_title(s):
    s = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", "", s or "")
    s = re.sub(r"\s+-\s+.*$", "", s)
    return norm(s)


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def dz(path):
    url = "https://api.deezer.com" + path
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "musester-crawl/1.0"})
            with urllib.request.urlopen(req, timeout=15) as r:
                d = json.load(r)
            if isinstance(d, dict) and d.get("error"):
                if (d["error"] or {}).get("code") == 4:  # quota : on patiente
                    time.sleep(2 + 2 * attempt)
                    continue
                return None
            return d
        except Exception:
            time.sleep(1 + attempt)
    return None


def dz_artist_id(name, known=None):
    if known:
        return known
    d = dz("/search/artist?limit=5&q=" + urllib.parse.quote(name))
    for a in (d or {}).get("data") or []:
        if norm(a.get("name")) == norm(name):
            return str(a["id"])
    return None


def anchors(uid, n, rng, res=None):
    """Artistes de départ, pondérés : écoutes et likes récents, découvertes
    gardées, et voisins des nuits précédentes que tu as écoutés (le pas
    suivant de la marche)."""
    since = _iso(datetime.now(timezone.utc) - timedelta(days=30))
    w = Counter()
    for r in fetchall("""SELECT t.artist_names FROM plays p JOIN tracks t ON t.id = p.track_id
                         WHERE p.user_id = ? AND p.played_at >= ?
                         AND (p.ms_played IS NULL OR p.ms_played >= 30000)""", (uid, since)):
        names = json.loads(r["artist_names"] or "[]")
        if names:
            w[(names[0], None)] += 1
    for r in fetchall("""SELECT t.artist_names FROM library l JOIN tracks t ON t.id = l.track_id
                         WHERE l.user_id = ? AND l.removed_at IS NULL AND l.added_at >= ?""", (uid, since)):
        names = json.loads(r["artist_names"] or "[]")
        if names:
            w[(names[0], None)] += 3
    # Le pas suivant : voisins trouvés par l'exploration puis écoutés
    for r in fetchall("""SELECT c.artist, c.dz_artist, COUNT(*) AS n FROM crawl_candidates c
                         JOIN plays p ON p.track_id = c.track_id AND p.user_id = c.user_id
                         WHERE c.user_id = ? AND c.status = 'added' GROUP BY c.artist, c.dz_artist""", (uid,)):
        w[(r["artist"], r["dz_artist"])] += 4 + 2 * r["n"]
    # Titres de départ récents (le matin, ou une playlist créée depuis un
    # titre) : leur scène d'abord, avec leurs artistes proches (5.21)
    week = _iso(datetime.now(timezone.utc) - timedelta(days=7))
    seed_ids = set()
    for r in fetchall("SELECT answers FROM generations WHERE user_id = ? AND created_at >= ?", (uid, week)):
        for x in (json.loads(r["answers"] or "{}") or {}).get("sounds") or []:
            if isinstance(x, dict) and x.get("id"):
                seed_ids.add(x["id"])
    for r in fetchall("""SELECT explain FROM managed_playlists WHERE user_id = ? AND status = 'kept'
                         AND updated_at >= ?""", (uid, week)):
        sid = (json.loads(r["explain"] or "{}") or {}).get("seed_id")
        if sid:
            seed_ids.add(sid)
    for tid in seed_ids:
        t = fetchall("SELECT artist_ids, artist_names FROM tracks WHERE id = ?", (tid,))
        if not t:
            continue
        for aid, name in list(zip(json.loads(t[0]["artist_ids"] or "[]"), json.loads(t[0]["artist_names"] or "[]")))[:2]:
            w[(name, None)] += 12
            for rel in fetchall("SELECT rel_name, rel_dz FROM artist_related WHERE artist_id = ? ORDER BY rank LIMIT 4",
                                (aid,)):
                w[(rel["rel_name"], rel["rel_dz"])] += 6
    rest = _iso(datetime.now(timezone.utc) - timedelta(days=ANCHOR_REST_DAYS))
    recent = {norm(r["anchor"]) for r in fetchall(
        "SELECT DISTINCT anchor FROM crawl_candidates WHERE user_id = ? AND created_at >= ?", (uid, rest))}
    # Réserve par scène (5.61) : pas d'ancrage dans une scène déjà fournie
    cands = [(k, v) for k, v in w.items() if norm(k[0]) not in recent and (res is None or res.artist_ok(k[0]))]
    out = []
    while cands and len(out) < n:
        tot = sum(v ** 0.7 for _, v in cands)
        x, acc = rng.uniform(0, tot), 0
        for i, (k, v) in enumerate(cands):
            acc += v ** 0.7
            if acc >= x:
                out.append(k)
                cands.pop(i)
                break
    return out


def crawl_user(uid, per_user, n_anchors, rng):
    active = fetchall("""SELECT COUNT(*) AS n FROM discovery WHERE user_id = ? AND source = 'crawl'
                         AND status = 'active'""", (uid,))[0]["n"]
    if active >= POOL_CAP:
        return {"skipped": "pool plein", "active": active}
    from ingest.reserve import Reserve
    res = Reserve(uid)
    if res.full:
        return {"skipped": "réserve pleine", "reserve": res.total}
    known, titles = set(), set()
    for r in fetchall("""SELECT t.name, t.artist_names FROM tracks t WHERE t.id IN (
                           SELECT track_id FROM library WHERE user_id = ?
                           UNION SELECT track_id FROM plays WHERE user_id = ?
                           UNION SELECT track_id FROM discovery WHERE user_id = ?)""", (uid, uid, uid)):
        names = json.loads(r["artist_names"] or "[]")
        if names:
            known.add((norm(names[0]), norm_title(r["name"])))
        if len(norm_title(r["name"])) >= 5:
            titles.add(norm_title(r["name"]))  # reprises d'un titre que tu connais : non
    seen = {r["dz_id"] for r in fetchall("SELECT dz_id FROM crawl_candidates WHERE user_id = ?", (uid,))}
    now = _iso(datetime.now(timezone.utc))
    rows, per_artist = [], Counter()
    budget = min(per_user, POOL_CAP - active)
    for name, dz_known in anchors(uid, n_anchors, rng, res):
        if len(rows) >= budget:
            break
        aid = dz_artist_id(name, dz_known)
        if not aid:
            continue
        got = 0
        for d in (dz(f"/artist/{aid}/radio?limit=50") or {}).get("data") or []:
            if len(rows) >= budget or got >= max(4, budget // max(1, n_anchors)):
                break
            a = (d.get("artist") or {}).get("name") or ""
            title = d.get("title_short") or d.get("title") or ""
            k = (norm(a), norm_title(title))
            if not a or str(d["id"]) in seen or k in known or k[1] in titles or per_artist[norm(a)] >= 2:
                continue
            if norm(a) == norm(name) and per_artist[norm(a)] >= 1:
                continue
            if re.search(r"\b(live|karaoke|instrumental version|remix|sped up|slowed)\b", title, re.I):
                continue
            seen.add(str(d["id"]))
            known.add(k)
            per_artist[norm(a)] += 1
            got += 1
            rows.append((uid, str(d["id"]), a, str((d.get("artist") or {}).get("id") or ""), title,
                         d.get("isrc"), name, 1, "new", now))
        time.sleep(0.3)
    executemany("""INSERT INTO crawl_candidates (user_id, dz_id, artist, dz_artist, title, isrc, anchor, hop, status,
                   created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""", rows)
    return {"added": len(rows), "anchors": len({r[6] for r in rows}), "pool": active}


def fill_fans(limit):
    """Nombre de fans Deezer de chaque artiste (5.20) : la notoriété que
    Spotify donne par titre est trop bancale (Stairway to Heaven à 2). Sert
    aux demandes « underground ». (fetched_at appartient à la synchro Spotify :
    on n'y touche pas.)"""
    rows = fetchall("SELECT id, name, deezer_id FROM artists WHERE nb_fan IS NULL LIMIT ?", (limit,))
    done = 0
    for r in rows:
        aid = r["deezer_id"] or dz_artist_id(r["name"])
        d = dz(f"/artist/{aid}") if aid else None
        fans = (d or {}).get("nb_fan")
        # Introuvable : -1, pour ne pas le redemander chaque nuit
        execute("UPDATE artists SET deezer_id = ?, nb_fan = ? WHERE id = ?",
                (str(aid) if aid else None, fans if fans is not None else -1, r["id"]))
        done += 1
        time.sleep(0.15)
    return done


def fill_related(limit):
    """Artistes proches de chaque artiste selon Deezer (5.21) : la base des
    scènes. Un artiste déjà fait est revu au bout de 90 jours."""
    old = _iso(datetime.now(timezone.utc) - timedelta(days=90))
    rows = fetchall("""SELECT id, name, deezer_id FROM artists WHERE related_at IS NULL OR related_at < ?
                       ORDER BY related_at IS NOT NULL, related_at LIMIT ?""", (old, limit))
    done = 0
    for r in rows:
        aid = r["deezer_id"] or dz_artist_id(r["name"])
        rel = ((dz(f"/artist/{aid}/related?limit=25") or {}).get("data") or []) if aid else []
        execute("DELETE FROM artist_related WHERE artist_id = ?", (r["id"],))
        executemany("""INSERT INTO artist_related (artist_id, rel_dz, rel_name, rel_norm, rank, nb_fan)
                       VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
                    [(r["id"], str(a["id"]), a.get("name") or "", norm(a.get("name")), i + 1, a.get("nb_fan"))
                     for i, a in enumerate(rel) if a.get("id")])
        execute("UPDATE artists SET related_at = ?, deezer_id = COALESCE(deezer_id, ?) WHERE id = ?",
                (_iso(datetime.now(timezone.utc)), str(aid) if aid else None, r["id"]))
        done += 1
        time.sleep(0.15)
    return done


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-user", type=int, default=80)
    ap.add_argument("--anchors", type=int, default=8)
    ap.add_argument("--fans", type=int, default=1500)
    args = ap.parse_args()
    init_schema()
    rng = random.Random()
    try:
        print("fans:", fill_fans(args.fans), flush=True)
    except Exception as e:
        print("fans: erreur", e, flush=True)
    try:
        print("voisins:", fill_related(args.fans), flush=True)
    except Exception as e:
        print("voisins: erreur", e, flush=True)
    users = [r["user_id"] for r in fetchall("SELECT DISTINCT user_id FROM library")]
    for uid in users:
        try:
            print(uid[:6], crawl_user(uid, args.per_user, args.anchors, rng), flush=True)
        except Exception as e:
            print(uid[:6], "erreur", e, flush=True)


if __name__ == "__main__":
    main()
