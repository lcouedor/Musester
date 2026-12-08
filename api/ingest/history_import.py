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
from ingest.library import fetch_heard_tracks
from util import parse_iso

logger = logging.getLogger(__name__)
TOLERANCE_S = 15


def _files(blobs: list):
    """blobs : [(nom, octets)] de fichiers .json ou .zip → (nom, octets) de
    chaque JSON d'écoutes audio, un à la fois (le zip n'est jamais décompressé
    en entier : un historique complet pèse plus de 100 Mo de JSON)."""
    for name, data in blobs:
        if name.lower().endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for n in z.namelist():
                    low = n.lower()
                    if low.endswith(".json") and "video" not in low and ("audio" in low or "streaming" in low):
                        yield n, z.read(n)
        else:
            yield name, data


def read_entries(blobs: list) -> list:
    """Écoutes normalisées (tuples compacts, voir normalize), fichier par
    fichier : seul un fichier JSON brut est en mémoire à la fois."""
    out = []
    for name, data in _files(blobs):
        try:
            items = json.loads(data.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            logger.warning("history import: %s illisible", name)
            continue
        del data
        if isinstance(items, list):
            out.extend(x for x in (normalize(i) for i in items if isinstance(i, dict)) if x)
        del items
    return out


# Une écoute : tuple plutôt que dict (≈ 160 000 écoutes pour 8 ans)
T, AT, TID, MS, SKIP, RS, RE, SHUF, PF = range(9)


def normalize(e: dict):
    """Entrée d'export → écoute (tuple), ou None (podcast, vidéo, entrée sans
    titre). L'adresse IP et le pays de l'export ne sont jamais gardés."""
    uri = e.get("spotify_track_uri") or ""
    if not uri.startswith("spotify:track:") or not e.get("ts"):
        return None
    dt = parse_iso(e["ts"])
    if not dt:
        return None
    return (dt.timestamp(), dt.strftime("%Y-%m-%dT%H:%M:%S.000Z"), uri.split(":")[-1],
            int(e.get("ms_played") or 0),
            None if e.get("skipped") is None else int(bool(e["skipped"])),
            e.get("reason_start"), e.get("reason_end"),
            None if e.get("shuffle") is None else int(bool(e["shuffle"])),
            (e.get("platform") or "")[:60] or None)


def run(job, user_id: str, blobs: list, sp=None) -> dict:
    job.update("Lecture des fichiers…", force=True)
    entries = read_entries(blobs)
    if not entries:
        raise ValueError("Aucune écoute de titre trouvée dans ces fichiers")
    entries.sort(key=lambda x: x[T])
    job.update(f"{len(entries)} écoutes lues, comparaison avec celles déjà connues…", force=True)

    api = {}
    for r in fetchall("SELECT track_id, played_at FROM plays WHERE user_id = ? AND (source IS NULL OR source = 'api')",
                      (user_id,)):
        dt = parse_iso(r["played_at"])
        if dt:
            api.setdefault(r["track_id"], []).append((dt.timestamp(), r["played_at"]))
    for v in api.values():
        v.sort()

    new_rows, merge_rows, used, same = [], [], set(), {}
    for e in entries:
        lst = api.get(e[TID])
        match = None
        if lst:
            lo = e[T] - e[MS] / 1000 - TOLERANCE_S
            i = bisect_left(lst, (lo, ""))
            while i < len(lst) and lst[i][0] <= e[T] + TOLERANCE_S:
                if lst[i][1] not in used:
                    match = lst[i][1]
                    break
                i += 1
        extra = (e[MS], e[SKIP], e[RS], e[RE], e[SHUF], e[PF])
        if match:
            used.add(match)
            merge_rows.append(extra + (user_id, match))
        else:
            # Plusieurs écoutes à la même seconde (écoutes hors ligne
            # synchronisées d'un coup) : des millisecondes les distinguent,
            # toujours les mêmes d'un import à l'autre (ordre stable)
            k = same.get(e[AT], 0)
            same[e[AT]] = k + 1
            at = e[AT] if not k else f"{e[AT][:-4]}{k:03d}Z"
            new_rows.append((user_id, at, e[TID], None) + extra + ("export",))

    job.update(f"Enregistrement : {len(new_rows)} nouvelles écoutes, {len(merge_rows)} complétées…", force=True)
    for i in range(0, len(new_rows), 2000):
        executemany("""INSERT INTO plays (user_id, played_at, track_id, context_uri, ms_played, skipped,
                       reason_start, reason_end, shuffle, platform, source)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""", new_rows[i:i + 2000])
        job.check_cancel()
        job.update(f"Enregistrement : {min(i + 2000, len(new_rows))}/{len(new_rows)} écoutes…")
    executemany("""UPDATE plays SET ms_played = ?, skipped = ?, reason_start = ?, reason_end = ?, shuffle = ?,
                   platform = ? WHERE user_id = ? AND played_at = ?""", merge_rows)

    # Titres écoutés souvent sans être connus de la base : leurs infos
    # (le reste suit à la collecte horaire, voir library.fetch_heard_tracks)
    fetched = 0
    if sp is not None:
        job.update("Infos des titres écoutés souvent…", force=True)
        try:
            fetched = fetch_heard_tracks(sp, user_id)
        except Exception as e:
            logger.warning("history import: track fetch failed: %s", e)
    first, last = entries[0][AT][:10], entries[-1][AT][:10]
    from engine.data import invalidate
    invalidate(user_id)
    return {"read": len(entries), "added": len(new_rows), "merged": len(merge_rows),
            "tracks_fetched": fetched, "from": first, "to": last}
