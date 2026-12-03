"""Import de l'historique d'écoute complet (export « Extended streaming
history » demandé à Spotify, livré sous 30 jours).

Fichiers JSON (Streaming_History_Audio_*.json), seuls ou dans le zip
d'origine. Chaque entrée : ts (fin de l'écoute, UTC), ms_played,
spotify_track_uri, reason_start, reason_end, shuffle, skipped, platform…
Les podcasts et entrées sans titre sont ignorés.

Dédoublonnage avec les écoutes déjà collectées par l'API : une écoute API du
même titre dont l'horodatage tombe dans la fenêtre de l'écoute exportée
(entre son début et sa fin, ± 15 s) est la même écoute → elle est complétée
(durée écoutée, raison de fin…) au lieu d'être dupliquée.

Ensuite, la collecte horaire existante suffit à tenir l'historique à jour.
"""
import io
import json
import logging
import zipfile
from bisect import bisect_left

from db import fetchall, executemany
from ingest.library import store_tracks
from util import parse_iso

logger = logging.getLogger(__name__)
TOLERANCE_S = 15


def read_entries(blobs: list) -> list:
    """blobs : [(nom, octets)] de fichiers .json ou .zip → entrées brutes."""
    out = []
    for name, data in blobs:
        if name.lower().endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = [n for n in z.namelist() if n.lower().endswith(".json") and "video" not in n.lower()
                         and ("audio" in n.lower() or "streaming" in n.lower())]
                out.extend(read_entries([(n, z.read(n)) for n in names]))
            continue
        try:
            items = json.loads(data.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            logger.warning("history import: %s illisible", name)
            continue
        if isinstance(items, list):
            out.extend(i for i in items if isinstance(i, dict))
    return out


def normalize(e: dict):
    """Entrée d'export → écoute, ou None (podcast, vidéo, entrée sans titre)."""
    uri = e.get("spotify_track_uri") or ""
    if not uri.startswith("spotify:track:") or not e.get("ts"):
        return None
    dt = parse_iso(e["ts"])
    if not dt:
        return None
    return {
        "track_id": uri.split(":")[-1],
        "played_at": dt.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "_t": dt.timestamp(),
        "ms_played": int(e.get("ms_played") or 0),
        "reason_start": e.get("reason_start"), "reason_end": e.get("reason_end"),
        "shuffle": None if e.get("shuffle") is None else int(bool(e["shuffle"])),
        "skipped": None if e.get("skipped") is None else int(bool(e["skipped"])),
        "platform": (e.get("platform") or "")[:60] or None,
    }


def run(job, user_id: str, blobs: list, sp=None) -> dict:
    job.update("Lecture des fichiers…", force=True)
    entries = [x for x in (normalize(e) for e in read_entries(blobs)) if x]
    if not entries:
        raise ValueError("Aucune écoute de titre trouvée dans ces fichiers")
    entries.sort(key=lambda x: x["_t"])
    job.update(f"{len(entries)} écoutes lues, comparaison avec celles déjà connues…", force=True)

    api = {}
    for r in fetchall("SELECT track_id, played_at FROM plays WHERE user_id = ? AND (source IS NULL OR source = 'api')",
                      (user_id,)):
        dt = parse_iso(r["played_at"])
        if dt:
            api.setdefault(r["track_id"], []).append((dt.timestamp(), r["played_at"]))
    for v in api.values():
        v.sort()

    new_rows, merge_rows, used = [], [], set()
    for e in entries:
        lst = api.get(e["track_id"])
        match = None
        if lst:
            lo = e["_t"] - e["ms_played"] / 1000 - TOLERANCE_S
            i = bisect_left(lst, (lo, ""))
            while i < len(lst) and lst[i][0] <= e["_t"] + TOLERANCE_S:
                if lst[i][1] not in used:
                    match = lst[i][1]
                    break
                i += 1
        extra = (e["ms_played"], e["skipped"], e["reason_start"], e["reason_end"], e["shuffle"], e["platform"])
        if match:
            used.add(match)
            merge_rows.append(extra + (user_id, match))
        else:
            new_rows.append((user_id, e["played_at"], e["track_id"], None) + extra + ("export",))

    job.update(f"Enregistrement : {len(new_rows)} nouvelles écoutes, {len(merge_rows)} complétées…", force=True)
    for i in range(0, len(new_rows), 2000):
        executemany("""INSERT INTO plays (user_id, played_at, track_id, context_uri, ms_played, skipped,
                       reason_start, reason_end, shuffle, platform, source)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""", new_rows[i:i + 2000])
        job.check_cancel()
    executemany("""UPDATE plays SET ms_played = ?, skipped = ?, reason_start = ?, reason_end = ?, shuffle = ?,
                   platform = ? WHERE user_id = ? AND played_at = ?""", merge_rows)

    # Titres inconnus écoutés au moins 3 fois : on récupère leurs infos
    counts = {}
    for e in entries:
        if e["ms_played"] >= 30000:
            counts[e["track_id"]] = counts.get(e["track_id"], 0) + 1
    known = {r["id"] for r in fetchall("SELECT id FROM tracks")}
    missing = [t for t, n in sorted(counts.items(), key=lambda x: -x[1]) if n >= 3 and t not in known][:2000]
    fetched = 0
    if missing and sp is not None:
        job.update(f"Infos de {len(missing)} titres écoutés souvent…", force=True)
        try:
            got = sp.tracks(missing)
            store_tracks(got)
            fetched = len(got)
        except Exception as e:
            logger.warning("history import: track fetch failed: %s", e)
    first, last = entries[0]["played_at"][:10], entries[-1]["played_at"][:10]
    from engine.data import invalidate
    invalidate(user_id)
    return {"read": len(entries), "added": len(new_rows), "merged": len(merge_rows),
            "tracks_fetched": fetched, "from": first, "to": last}
