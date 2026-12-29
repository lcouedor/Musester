"""Préparation : met la base à jour avant/pendant que l'utilisateur répond aux
questions du jour. Reprenable à tout moment ; la première exécution (≈1500
likes) prend quelques minutes, les suivantes quelques secondes.
"""
import logging
import threading
from concurrent.futures import ThreadPoolExecutor

from db import fetchone, fetchall
from util import jloads
from engine.data import load_catalog
from engine.params import merged
from ingest import library, classify, discovery
from services import llm
from services.auth import get_valid_token
from services.jobs import Cancelled
from services.spotify import Spotify
from util import state_get, state_set, days_since, now_iso, settings_get

logger = logging.getLogger(__name__)


def _since_days(n):
    from datetime import datetime, timedelta, timezone
    return (datetime.now(timezone.utc) - timedelta(days=n)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _hours_since(iso):
    return days_since(iso) * 24 if iso else 1e9


def enrich_and_classify(user_id: str, job=None) -> dict:
    """Pipeline : enrichissement par blocs de 100, la classification d'un bloc
    tourne pendant qu'on enrichit le suivant."""
    to_enrich = classify.pending_tracks(user_id, "enrich")
    total_ai = len(classify.pending_tracks(user_id, "ai"))
    stats = {"enriched": 0, "classified": 0}
    if not total_ai and not to_enrich:
        return stats
    done_ai = [0]

    def cls(chunk):
        n = classify.classify(chunk)
        done_ai[0] += n
        return n

    with ThreadPoolExecutor(2) as ex:
        futs = []
        for i in range(0, len(to_enrich), 100):
            chunk = to_enrich[i:i + 100]
            stats["enriched"] += classify.enrich(chunk, job)
            futs.append(ex.submit(cls, chunk))
            if job:
                job.check_cancel()
                job.update(f"Analyse de ta bibliothèque : {min(i + 100, len(to_enrich))}/{len(to_enrich)} morceaux "
                           f"(classés : {done_ai[0]})",
                           {"step": "analyse", "done": min(i + 100, len(to_enrich)), "total": len(to_enrich),
                            "classified": done_ai[0]}, force=True)
        for f in futs:
            try:
                f.result()
            except Exception as e:
                logger.warning("classify chunk failed: %s", e)
    # Morceaux déjà enrichis mais pas encore classés (reprise après coupure)
    rest = classify.pending_tracks(user_id, "ai")
    if rest:
        if job:
            job.update(f"Classification IA : {len(rest)} morceaux restants", force=True)
        classify.classify(rest, job)
    stats["classified"] = done_ai[0] + len(rest)
    return stats


def run(job, user_id: str, force: bool = False) -> dict:
    sp = Spotify(get_valid_token(user_id))
    out = {}

    job.update("Récupération de tes écoutes récentes…", force=True)
    out["plays"] = library.collect_plays(sp, user_id)

    full = force or _hours_since(state_get(user_id, "last_full_likes_sync")) > 20
    job.update("Synchronisation de tes titres likés…", force=True)
    out["likes"] = library.sync_likes(sp, user_id, full=full, job=job)

    if force or _hours_since(state_get(user_id, "last_top_sync")) > 12:
        job.update("Tes tops Spotify, artistes suivis et albums…", force=True)
        # Étapes facultatives : un scope manquant ou une erreur ponctuelle
        # ne doit pas bloquer l'analyse de la bibliothèque.
        for key, fn in (("top", library.sync_top), ("followed", library.sync_followed),
                        ("albums", library.sync_saved_albums)):
            try:
                out[key] = fn(sp, user_id)
            except Cancelled:
                raise
            except Exception as e:
                logger.warning("prep step %s failed: %s", key, e)
                out[key] = f"error: {e}"

    # Titres de ton historique écoutés souvent mais inconnus de la base
    # (5.47) : tous d'un coup ici, analysés juste après comme tes likes
    try:
        if library.heard_missing(user_id):
            job.update("Titres de ton historique…", force=True)
            out["heard"] = library.fetch_heard_tracks(sp, user_id, limit=1500)
    except Cancelled:
        raise
    except Exception as e:
        logger.warning("heard tracks fetch failed: %s", e)

    job.update("Détails des artistes…", force=True)
    try:
        out["artists"] = library.fetch_artist_details(sp, job=job)
    except Exception as e:
        logger.warning("artist details failed: %s", e)

    out["analyse"] = enrich_and_classify(user_id, job)

    # Découverte : une fois par jour, et seulement quand la bibliothèque est
    # assez classée pour savoir ce qu'on aime.
    counts = library_counts(user_id)
    from engine.data import busy, is_busy
    if counts["liked"] and counts["classified_liked"] / counts["liked"] >= 0.9 and \
            (force or _hours_since(state_get(user_id, "last_discovery")) > 20):
        if is_busy() and not force:
            # Une génération tient déjà sa copie du catalogue (5.60) : la
            # découverte attend la collecte suivante plutôt que d'en ajouter une
            out["discovery"] = "later"
        else:
            with busy():
                params = merged(settings_get(user_id).get("engine"))
                catalog = load_catalog(user_id, params)
                try:
                    out["discovery"] = discovery.refresh(sp, user_id, catalog, job)
                except Cancelled:
                    raise
                except Exception as e:
                    logger.warning("discovery failed: %s", e)
                    out["discovery"] = f"error: {e}"
                finally:
                    catalog.clear()
            out["analyse_discovery"] = enrich_and_classify(user_id, job)

    state_set(user_id, "last_prep", now_iso())
    from engine.data import invalidate
    invalidate(user_id)
    out["llm_usage"] = dict(llm.usage)
    return out


def library_counts(user_id: str) -> dict:
    r = fetchone("""SELECT COUNT(*) AS liked, COUNT(a.track_id) AS classified_liked
                    FROM library l LEFT JOIN track_ai a ON a.track_id = l.track_id
                    WHERE l.user_id = ? AND l.removed_at IS NULL""", (user_id,))
    d = fetchone("""SELECT COUNT(*) AS pool, COUNT(a.track_id) AS classified_pool
                    FROM discovery x LEFT JOIN track_ai a ON a.track_id = x.track_id
                    WHERE x.user_id = ? AND x.status = 'active'""", (user_id,))
    return {**r, **d}


def collect_recent(user_id: str, sp=None) -> dict:
    """« Récupérer l'activité récente » : la même collecte que le passage
    périodique (écoutes récentes + nouveaux likes), puis recalcul des signaux
    (le catalogue en cache est invalidé). Les nouveaux likes à analyser
    lancent la préparation."""
    from engine.data import invalidate
    sp = sp or Spotify(get_valid_token(user_id))
    out = {"plays": library.collect_plays(sp, user_id),
           "likes": library.sync_likes(sp, user_id, full=False)["new"]}
    invalidate(user_id)
    if classify.pending_tracks(user_id, "ai", limit=1) or library.heard_missing(user_id):
        from services import jobs
        out["prep_job"] = jobs.running("prep", user_id) or jobs.start("prep", user_id, run, user_id, False)
    return out


_lyrics_lock = threading.Lock()


def _retry_lyrics_in_background():
    def go():
        if not _lyrics_lock.acquire(blocking=False):
            return
        try:
            res = classify.retry_lyrics()
            if res["tried"]:
                logger.info("lyrics retry: %s", res)
        except Exception as e:
            logger.warning("lyrics retry failed: %s", e)
        finally:
            _lyrics_lock.release()
    threading.Thread(target=go, daemon=True, name="lyrics-retry").start()


def collect_all():
    """Appelé périodiquement (GitHub Actions) : récupère les écoutes récentes
    et les nouveaux likes de chaque utilisateur. Rapide, idempotent."""
    from services.auth import all_user_ids
    res = {}
    for uid in all_user_ids():
        try:
            sp = Spotify(get_valid_token(uid))
            try:
                from daily import gone
                gone.check(uid, force=True, sp=sp)
            except Exception as e:
                logger.warning("gone check failed for %s: %s", uid, e)
            # Tes ajouts / retraits faits dans Spotify (5.54)
            try:
                from daily.playlist_sync import pull_all
                pull_all(uid, sp)
            except Exception as e:
                logger.warning("playlist pull failed for %s: %s", uid, e)
            res[uid] = {"plays": library.collect_plays(sp, uid),
                        "likes": library.sync_likes(sp, uid, full=False)["new"]}
            # Titres écoutés souvent mais inconnus (historique importé) → base,
            # puis analysés comme les likes par la préparation lancée plus bas
            try:
                res[uid]["heard"] = library.fetch_heard_tracks(sp, uid)
            except Exception as e:
                logger.warning("heard tracks fetch failed for %s: %s", uid, e)
            # Des likes pas encore analysés : on lance l'analyse tout de suite
            # (reprenable), pour que l'app soit prête à l'ouverture.
            # Titres trouvés la nuit de proche en proche → pool (5.18)
            try:
                from ingest.discovery import resolve_crawl
                res[uid]["crawl"] = resolve_crawl(sp, uid)
            except Exception as e:
                logger.warning("crawl resolve failed for %s: %s", uid, e)
            # Nouveaux sous-genres (titres classés depuis) → leur scène (5.21)
            try:
                from engine.scene import map_subgenres
                subs = [(jloads(r["data"], {}) or {}).get("subgenre") for r in fetchall(
                    "SELECT data FROM track_ai WHERE classified_at >= ?", (_since_days(3),))]
                res[uid]["scenes"] = map_subgenres(subs)
            except Exception as e:
                logger.warning("scenes failed: %s", e)
            res[uid]["counts"] = library_counts(uid)
            last = state_get(uid, "last_prep_job")
            if last:
                from services import jobs as _j
                row = _j.get(last)
                if row:
                    res[uid]["last_job"] = {"status": row["status"], "message": row["message"],
                                            "error": row["error"], "stale": row["stale"]}
            pending = len(classify.pending_tracks(uid, "ai", limit=1))
            if pending:
                from services import jobs
                res[uid]["prep_job"] = jobs.start("prep", uid, run, uid, False)
                state_set(uid, "last_prep_job", res[uid]["prep_job"])
        except Exception as e:
            logger.warning("collect failed for %s: %s", uid, e)
            res[uid] = {"error": str(e)[:200]}
    # Paroles manquées : nouvel essai en arrière-plan (lrclib est lent)
    _retry_lyrics_in_background()
    # Ménage de la base, une fois par jour au plus (5.24)
    try:
        from ingest import cleanup
        res["_cleanup"] = cleanup.run()
    except Exception as e:
        logger.warning("cleanup failed: %s", e)
    return res
