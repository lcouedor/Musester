"""Génération du jour : intentions → moteur → synchronisation Spotify →
historique. Idempotent : régénérer réutilise les playlists Spotify du jour
(contenu remplacé), ne crée jamais de doublon.
"""
import hashlib
import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from daily import rules as rules_mod
from daily.questions import habits, interpret_free_text
from db import fetchall, fetchone, execute, executemany
from engine.compose import compose_day, merge_contexts, category_targets, CATEGORY_FR
from engine.data import load_catalog
from engine.fit import context_fit, theme_coherence
from ingest import classify, discovery
from engine.params import merged
from engine.retention import playlists_to_delete
from engine.vocab import DISCOVERY_LEVELS, CONTEXTS, VIBES
from services.auth import get_valid_token
from services.spotify import Spotify, SpotifyError
from util import jloads, jdumps, now_iso, settings_get

logger = logging.getLogger(__name__)


def build_intent(answers: dict, params: dict) -> dict:
    contexts = [c for c in answers.get("contexts", []) if c in CONTEXTS]
    intent = {
        "contexts": contexts,
        "vibe": answers.get("vibe") if answers.get("vibe") in VIBES else "auto",
        "discovery": DISCOVERY_LEVELS.get(answers.get("discovery"), 0.4),
        "universes": answers.get("universes") or [],
        "avoid_universes": [], "energy_shift": 0, "durations": {},
    }
    adj = answers.get("_free") or {}
    if adj:
        for c in adj.get("add_contexts", []):
            if c not in intent["contexts"]:
                intent["contexts"].append(c)
        intent["contexts"] = [c for c in intent["contexts"] if c not in adj.get("remove_contexts", [])]
        if adj.get("vibe") and adj["vibe"] != "auto":
            intent["vibe"] = adj["vibe"]
        if adj.get("discovery") in DISCOVERY_LEVELS:
            intent["discovery"] = DISCOVERY_LEVELS[adj["discovery"]]
        intent["universes"] = list(dict.fromkeys(intent["universes"] + adj.get("prefer_universes", [])))
        intent["avoid_universes"] = adj.get("avoid_universes", [])
        intent["energy_shift"] = adj.get("energy_shift", 0)
        for d in adj.get("durations", []):
            intent["durations"][d["context"]] = max(params["min_minutes"], min(300, d["minutes"]))
    intent["contexts"] = merge_contexts(intent["contexts"])[: params["max_playlists"]]
    return intent


def _fmt_day(day: str) -> str:
    d = date.fromisoformat(day)
    return d.strftime("%d/%m/%Y")


def _description(plan: dict) -> str:
    mix = plan["mix"]
    parts = [f"{n} {CATEGORY_FR[c].lower()}" for c, n in sorted(mix.items(), key=lambda x: -x[1]) if n]
    return (f"Musester · {CONTEXTS[plan['context']]['desc']} · {round(plan['duration_ms'] / 60000)} min · "
            + ", ".join(parts[:4]))


def run(job, user_id: str, day: str, mode: str, answers: dict = None, only_context: str = None) -> dict:
    params = merged(settings_get(user_id).get("engine"))
    answers = dict(answers or {})

    prev = fetchone("""SELECT * FROM generations WHERE user_id = ? AND day = ?
                       ORDER BY created_at DESC LIMIT 1""", (user_id, day))
    attempt = (prev["attempt"] + 1) if prev else 1

    if only_context:
        if not prev:
            raise ValueError("Aucune génération aujourd'hui à régénérer")
        answers = jloads(prev["answers"], {})
        mode = prev["mode"]
    elif mode == "auto":
        answers = {k: v for k, v in habits(user_id, day).items() if not k.startswith("_")}
    elif mode == "again" and prev:
        answers = jloads(prev["answers"], {})
        mode = prev["mode"]

    if answers.get("free_text") and "_free" not in answers:
        job.update("Je lis ta demande…", force=True)
        answers["_free"] = interpret_free_text(answers["free_text"])

    intent = build_intent(answers, params)
    if not intent["contexts"]:
        raise ValueError("Aucun contexte d'écoute retenu pour aujourd'hui")

    job.update("Chargement de ta bibliothèque…", force=True)
    catalog = load_catalog(user_id, params)
    classified = sum(1 for t in catalog["tracks"].values() if t.get("f"))
    if classified < 30:
        raise ValueError("Bibliothèque pas encore analysée — lance la préparation d'abord")

    active_today = fetchall("""SELECT * FROM managed_playlists WHERE user_id = ? AND day = ? AND status = 'active'""",
                            (user_id, day))
    today_used, today_artists, today_themes = {}, {}, []
    run_intent = dict(intent)
    if only_context:
        run_intent["contexts"] = [only_context]
        for p in active_today:
            if p["context"] == only_context:
                continue
            th = (jloads(p["explain"], {}) or {}).get("theme")
            if th:
                today_themes.append(th)
            for tid in jloads(p["track_ids"], []):
                today_used[tid] = today_used.get(tid, 0) + 1
                for a in (catalog["tracks"].get(tid) or {}).get("artist_ids", []):
                    today_artists[a] = today_artists.get(a, 0) + 1

    active_rules = rules_mod.active(user_id)
    run_intent["rules"] = active_rules
    seed = int(hashlib.sha1(f"{user_id}|{day}|{attempt}|{only_context}".encode()).hexdigest()[:8], 16)
    job.update("Composition des playlists…", force=True)

    # Titres écartés « pas aujourd'hui » depuis une playlist : pas ce jour-là
    from daily.edit import skipped_today
    skip = skipped_today(user_id, day)

    def compose(banned=None):
        banned = {k: set(v) for k, v in (banned or {}).items()}
        if skip:
            banned["*"] = banned.get("*", set()) | skip
        return compose_day(catalog, run_intent, params, seed=seed, today_used=today_used,
                           today_artists=today_artists, today_themes=today_themes, banned=banned)
    plans = compose()
    sp = Spotify(get_valid_token(user_id))

    # Découverte dynamique : si une playlist du jour manque de titres à te
    # faire découvrir dans SON style et SON contexte, on en cherche maintenant.
    if intent["discovery"] >= 0.35:
        gaps = _discovery_gaps(plans, catalog, params, intent)
        if gaps:
            job.update("Je cherche des découvertes pour " + ", ".join(CONTEXTS[c]["label"] for c, _, _ in gaps)
                       + "…", force=True)
            if _fetch_discoveries(sp, user_id, catalog, gaps, answers):
                catalog = load_catalog(user_id, params)
                plans = compose()

    # Règles personnelles : vérification par l'IA, retrait + remplacement
    checks = {}
    if active_rules:
        job.update("Je vérifie tes règles…", force=True)
        viol = rules_mod.verify(plans, active_rules, catalog["tracks"])
        if viol:
            banned = {}
            for v in viol:
                banned.setdefault(v["context"], set()).add(v["track_id"])
            plans = compose(banned)
        for p in plans:
            removed = [{"name": catalog["tracks"][v["track_id"]]["name"],
                        "artist": (catalog["tracks"][v["track_id"]]["artist_names"] or [""])[0], "why": v["why"]}
                       for v in viol if v["context"] == p["context"]]
            checks[p["context"]] = {"rules": len(active_rules), "removed": removed}

    # Ce qu'il faut pour recalculer un remplaçant plus tard (correction depuis la playlist)
    run_intent_public = {k: v for k, v in run_intent.items() if k != "rules"}
    gen_id = uuid.uuid4().hex
    now = now_iso()
    execute("""INSERT INTO generations (id, user_id, day, mode, answers, intent, status, attempt, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, 'running', ?, ?, ?)""",
            (gen_id, user_id, day, mode, jdumps(answers), jdumps(intent), attempt, now, now))

    by_ctx = {p["context"]: p for p in active_today}
    results, errors = [], []

    for plan in plans:
        ctx = plan["context"]
        job.update(f"Synchronisation Spotify : {plan['label']}…", force=True)
        if not plan["tracks"]:
            errors.append(f"{plan['label']} : aucun morceau compatible")
            continue
        name = f"{plan['label']} — {_fmt_day(day)}"
        desc = _description(plan)
        existing = by_ctx.get(ctx)
        sid, created = None, False
        try:
            if existing:
                try:
                    sp.update_details(existing["spotify_id"], name=name, description=desc)
                    sp.replace_items(existing["spotify_id"], plan["tracks"])
                    sid = existing["spotify_id"]
                except SpotifyError as e:
                    if e.status != 404:
                        raise
                    # Supprimée à la main dans Spotify : on en recrée une
                    execute("UPDATE managed_playlists SET status = 'gone', deleted_at = ? WHERE spotify_id = ?",
                            (now_iso(), existing["spotify_id"]))
                    existing = None
            if not sid:
                pl = sp.create_playlist(user_id, name, desc)
                sid, created = pl["id"], True
                # Enregistré AVANT d'ajouter les morceaux : si la suite échoue,
                # la playlist reste identifiée comme nôtre (nettoyable)
                execute("""INSERT INTO managed_playlists (spotify_id, user_id, day, context, name, status, generation_id,
                           regen_count, created_at, updated_at, sync_status)
                           VALUES (?, ?, ?, ?, ?, 'active', ?, 0, ?, ?, 'pending')""",
                        (sid, user_id, day, ctx, name, gen_id, now_iso(), now_iso()))
                sp.replace_items(sid, plan["tracks"])
            sync = "ok"
        except SpotifyError as e:
            logger.error("Sync failed for %s: %s", ctx, e)
            sync = f"error: {e}"
            errors.append(f"{plan['label']} : échec de synchronisation ({e.status})")
            if not sid:
                continue
        execute("""UPDATE managed_playlists SET name = ?, generation_id = ?, duration_ms = ?, track_ids = ?,
                   explain = ?, sync_status = ?, updated_at = ?, regen_count = regen_count + ?
                   WHERE spotify_id = ?""",
                (name, gen_id, plan["duration_ms"], jdumps(plan["tracks"]),
                 jdumps({**{k: plan.get(k) for k in ("explain", "mix", "targets", "theme", "theme_masses", "warnings",
                                                     "musts", "pool_size", "families")},
                         "rules": checks.get(ctx), "intent": run_intent_public, "seed": seed}),
                 sync, now_iso(), 0 if created else 1, sid))
        execute("DELETE FROM proposals WHERE user_id = ? AND playlist_id = ?", (user_id, sid))
        executemany("""INSERT INTO proposals (user_id, playlist_id, track_id, day, proposed_at, category)
                       VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
                    [(user_id, sid, tid, day, now_iso(), plan["explain"][tid]["cat"]) for tid in plan["tracks"]])
        results.append({"context": ctx, "name": name, "spotify_id": sid, "tracks": len(plan["tracks"]),
                        "minutes": round(plan["duration_ms"] / 60000), "warnings": plan["warnings"],
                        "mix": plan["mix"], "theme": plan["theme"], "created": created})

    # Régénération complète : les playlists du jour qui ne sont plus justifiées
    # par les réponses sont supprimées (elles nous appartiennent, datées d'aujourd'hui).
    removed = []
    if not only_context:
        kept = {r["context"] for r in results}
        for p in active_today:
            if p["context"] not in kept:
                _delete(sp, p, "replaced")
                removed.append(p["name"])

    # Rétention (déclenchée uniquement ici, au moment d'une génération)
    job.update("Nettoyage des anciennes playlists…", force=True)
    active = fetchall("SELECT spotify_id, day, name FROM managed_playlists WHERE user_id = ? AND status = 'active'",
                      (user_id,))
    expired = []
    for sid in playlists_to_delete(active, day):
        p = next(x for x in active if x["spotify_id"] == sid)
        if _delete(sp, p, "expired"):
            expired.append(p["name"])

    summary = {
        "playlists": results, "errors": errors, "removed": removed, "expired": expired,
        "unplaced_musts": plans[0]["unplaced_musts"] if plans else [],
        "intent": intent, "free_summary": (answers.get("_free") or {}).get("summary"),
    }
    from engine.data import invalidate
    invalidate(user_id)
    status = "done" if not errors else ("partial" if results else "error")
    execute("UPDATE generations SET status = ?, summary = ?, updated_at = ? WHERE id = ?",
            (status, jdumps(summary), now_iso(), gen_id))
    return summary


def _discovery_gaps(plans, catalog, params, intent) -> list:
    """[(contexte, thème, nombre voulu)] pour les playlists où le pool ne
    contient pas assez de découvertes compatibles (contexte + style)."""
    gaps = []
    for p in plans:
        n_tracks = max(10, len(p["tracks"]))
        tg = category_targets(intent["discovery"], params["novelty_factor"].get(p["context"], 0.8))
        needed = max(2, round((tg["new_artist"] + tg["deep_cut"]) * n_tracks))
        avail = 0
        for t in catalog["tracks"].values():
            if t["liked"] or not t.get("f") or not t.get("disc"):
                continue
            if theme_coherence(t["f"], p["theme"]) < params["coherence_floor"]:
                continue
            if context_fit(t["f"], p["context"])[0] >= params["fit_threshold"]:
                avail += 1
        if avail < 2 * needed:
            gaps.append((p["context"], p["theme"], min(12, 2 * needed - avail + 2)))
    return gaps[:3]


def _fetch_discoveries(sp, user_id, catalog, gaps, answers) -> int:
    extra = (answers.get("_free") or {}).get("summary") or ""

    def one(g):
        ctx, theme, n = g
        try:
            return discovery.themed(sp, user_id, catalog, theme, ctx, n, extra)
        except Exception as e:
            logger.warning("themed discovery %s/%s failed: %s", ctx, theme, e)
            return []
    with ThreadPoolExecutor(3) as ex:
        ids = [i for lst in ex.map(one, gaps) for i in lst]
    if not ids:
        return 0
    # Analyse immédiate des nouveaux titres (paroles + classement IA)
    ph = ",".join("?" * len(ids))
    rows = fetchall(f"""SELECT id, name, artist_ids, artist_names, album_name, release_date, duration_ms, isrc
                        FROM tracks WHERE id IN ({ph})""", ids)
    for r in rows:
        r["artist_names"] = jloads(r["artist_names"], [])
        r["artist_ids"] = jloads(r["artist_ids"], [])
    try:
        classify.enrich(rows)
        return classify.classify(rows)
    except Exception as e:
        logger.warning("themed classify failed: %s", e)
        return 0


def _delete(sp: Spotify, p: dict, reason: str) -> bool:
    try:
        sp.delete_playlist(p["spotify_id"])
    except SpotifyError as e:
        if e.status not in (404, 400):
            logger.warning("Could not delete %s: %s", p["spotify_id"], e)
            return False
    execute("UPDATE managed_playlists SET status = ?, deleted_at = ? WHERE spotify_id = ?",
            (reason, now_iso(), p["spotify_id"]))
    return True
