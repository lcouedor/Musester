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
from daily.questions import habits, interpret_free_text, ENERGY_SHIFT, TIME_FACTOR
from db import fetchall, fetchone, execute, executemany
from engine.compose import compose_day, merge_contexts, category_targets, CATEGORY_FR
from engine.vocab import CONTEXT_MERGE
from engine.data import load_catalog
from engine.fit import context_fit, theme_coherence
from ingest import classify, discovery
from engine.params import merged
from engine.slots import assign_slots, FREE_NAME, FREE_DESC
from engine.vocab import DISCOVERY_LEVELS, CONTEXTS, VIBES, FAMILY_FR, SOUND_CONTEXTS, is_sound
from services.auth import get_valid_token
from services.spotify import Spotify, SpotifyError
from util import jloads, jdumps, now_iso, settings_get

logger = logging.getLogger(__name__)


def sound_answers(answers: dict) -> list:
    """Titres de départ choisis le matin (5.15) : [{id, label}]."""
    return [s for s in (answers.get("sounds") or []) if isinstance(s, dict) and s.get("id")][:len(SOUND_CONTEXTS)]


def build_intent(answers: dict, params: dict, catalog: dict = None, rules: list = None) -> dict:
    sounds = sound_answers(answers)
    groups = []
    if sounds:
        # Une playlist par groupe de titres qui vont ensemble (5.16), construite
        # autour de leur son ; sans catalogue, un titre = une playlist
        from engine.compose import group_sounds
        groups = group_sounds(catalog, sounds, params) if catalog else [[s] for s in sounds]
        groups = groups[:params["max_playlists"]]
        contexts = SOUND_CONTEXTS[:len(groups)]
    else:
        contexts = [c for c in answers.get("contexts", []) if c in CONTEXTS]
    intent = {
        "contexts": contexts,
        "vibe": answers.get("vibe") if answers.get("vibe") in VIBES else "auto",
        "discovery": DISCOVERY_LEVELS.get(answers.get("discovery"), 0.4),
        "universes": answers.get("universes") or [],
        "avoid_universes": [], "energy_shift": ENERGY_SHIFT.get(answers.get("energy"), 0), "durations": {},
        "avoid_families": [f for f in (answers.get("avoid") or []) if f in FAMILY_FR],
    }
    # Temps d'écoute prévu : allonge ou raccourcit toutes les playlists du jour
    tf = TIME_FACTOR.get(answers.get("time"))
    if tf and tf != 1.0:
        for c in contexts:
            c2 = CONTEXT_MERGE.get(c, c)
            intent["durations"][c2] = max(params["min_minutes"], min(300, round(params["durations"].get(c2, 60) * tf / 5) * 5))
    # Découverte réglée playlist par playlist
    byc = {CONTEXT_MERGE.get(c, c): DISCOVERY_LEVELS[v] for c, v in (answers.get("discovery_by_ctx") or {}).items()
           if v in DISCOVERY_LEVELS and c in CONTEXTS}
    if byc:
        intent["discovery_by_ctx"] = byc
    if sounds:
        intent["seeds"] = {c: {"kind": "track", "id": g[0]["id"], "label": g[0].get("label") or "",
                               "ids": [s["id"] for s in g], "labels": [s.get("label") or "" for s in g],
                               **({"note": g[0]["note"]} if g[0].get("note") else {}),
                               **({"solo": True} if g[0].get("solo") else {})}
                           for c, g in zip(contexts, groups)}
        # Message propre à une playlist : ajuste SON son seulement
        notes = {}
        for c, g in zip(contexts, groups):
            nt = g[0].get("_note") or {}
            if nt:
                notes[c] = {"energy_shift": nt.get("energy_shift") or 0,
                            "vocals": nt.get("vocals"), "calm": bool(nt.get("calm")),
                            "prefer_families": [f for f in nt.get("prefer_families") or [] if f in FAMILY_FR],
                            "avoid_families": [f for f in nt.get("avoid_families") or [] if f in FAMILY_FR],
                            "prefer_universes": nt.get("prefer_universes") or [],
                            "popularity": nt.get("popularity") or "any", "texture": nt.get("texture") or "any",
                            "summary": nt.get("summary") or ""}
        # « Underground », « planant » dits en fin de questions : valent pour
        # toutes les playlists qui n'ont pas leur propre message
        glob = {k: (answers.get("_free") or {}).get(k) for k in ("popularity", "texture")}
        glob = {k: v for k, v in glob.items() if v and v != "any"}
        if glob:
            for c in contexts:
                notes.setdefault(c, {"prefer_families": [], "avoid_families": [], **glob})
        if notes:
            intent["notes"] = notes
    seed = answers.get("seed")
    if not sounds and isinstance(seed, dict) and seed.get("kind") in ("track", "artist") and seed.get("id"):
        intent["seed"] = {k: seed.get(k) for k in ("kind", "id", "label", "context")}
    adj = answers.get("_free") or {}
    if adj:
        if not sounds:
            for c in adj.get("add_contexts", []):
                if c not in intent["contexts"]:
                    intent["contexts"].append(c)
            intent["contexts"] = [c for c in intent["contexts"] if c not in adj.get("remove_contexts", [])]
        # Le moment décrit en quelques mots : ajuste le son (voix, calme)
        moment = {k: adj[k] for k in ("vocals", "calm") if adj.get(k) not in (None, "any", False)}
        if moment:
            intent["moment"] = moment
        if adj.get("vibe") and adj["vibe"] != "auto":
            intent["vibe"] = adj["vibe"]
        if adj.get("discovery") in DISCOVERY_LEVELS:
            intent["discovery"] = DISCOVERY_LEVELS[adj["discovery"]]
        intent["universes"] = list(dict.fromkeys(intent["universes"] + adj.get("prefer_universes", [])))
        intent["avoid_universes"] = adj.get("avoid_universes", [])
        if adj.get("energy_shift"):
            intent["energy_shift"] = adj["energy_shift"]
        for d in adj.get("durations", []):
            for c in (intent["contexts"] if sounds else [d["context"]]):
                intent["durations"][c] = max(params["min_minutes"], min(300, d["minutes"]))
    intent["contexts"] = merge_contexts(intent["contexts"])[: params["max_playlists"]]
    # Plusieurs moments décrits (« focus la journée et sport le soir ») : un
    # par playlist, celle qui lui va le mieux, ou une playlist de plus (5.17)
    moments = [m for m in (adj.get("moments") or []) if m.get("context") in CONTEXTS]
    if sounds and catalog and len(moments) >= 2:
        from engine.compose import assign_moments
        intent.pop("moment", None)
        intent["energy_shift"] = ENERGY_SHIFT.get(answers.get("energy"), 0)
        assign_moments(catalog, intent, moments, params, rules)
    return intent


def _fmt_day(day: str) -> str:
    d = date.fromisoformat(day)
    return d.strftime("%d/%m/%Y")


def _description(plan: dict, day: str = None) -> str:
    mix = plan["mix"]
    parts = [f"{n} {CATEGORY_FR[c].lower()}" for c, n in sorted(mix.items(), key=lambda x: -x[1]) if n]
    if is_sound(plan["context"]) and plan.get("seed"):
        from engine.compose import MOMENT_WHEN
        labels = plan["seed"].get("labels") or [plan["seed"]["label"]]
        what = ("Autour de " + " et ".join(f"« {l} »" for l in labels)
                + " · idéale pour " + " ou ".join(MOMENT_WHEN[m] for m in plan.get("moments") or []))
    else:
        what = CONTEXTS[plan["context"]]["desc"]
    return (f"Musester · {what} · {round(plan['duration_ms'] / 60000)} min · "
            + ", ".join(parts[:4]) + (f" · du {_fmt_day(day)}" if day else ""))


def run(job, user_id: str, day: str, mode: str, answers: dict = None, only_context: str = None,
        seed_pick: dict = None) -> dict:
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
        answers.pop("contexts", None)
        answers["sounds"] = _auto_sounds(user_id, day)
    elif mode == "again" and prev:
        answers = jloads(prev["answers"], {})
        mode = prev["mode"]
    elif mode == "seed":
        # Playlist à partir d'un titre : s'ajoute à l'intention du jour (seule
        # la playlist qui lui va le mieux est refaite), ou démarre la journée
        if prev:
            answers = jloads(prev["answers"], {})
            mode = prev["mode"]
        else:
            answers = {k: v for k, v in habits(user_id, day).items() if not k.startswith("_")}
            answers.pop("contexts", None)
            mode = "auto"
    sound_pick = None
    if seed_pick and seed_pick.get("kind") == "track" and (sound_answers(answers) or not prev):
        # Nouvelle façon (5.15) : le titre devient une playlist de plus du
        # jour, ou remplace la dernière si elles sont déjà toutes prises
        sounds = [s for s in sound_answers(answers) if s["id"] != seed_pick["id"]]
        if len(sounds) >= params["max_playlists"]:
            sounds = sounds[:params["max_playlists"] - 1]
        # Toujours une playlist à lui (jamais fusionné avec un autre titre),
        # avec son petit message éventuel (« rock doux »)
        sounds.append({"id": seed_pick["id"], "label": seed_pick.get("label") or "", "solo": True,
                       **({"note": seed_pick["note"]} if seed_pick.get("note") else {})})
        answers["sounds"] = sounds
        answers.pop("contexts", None)
        sound_pick = SOUND_CONTEXTS[len(sounds) - 1]
        if prev:
            only_context = sound_pick
        mode = "guided" if mode in ("seed", "auto") else mode
    elif seed_pick:
        answers["seed"] = seed_pick

    if answers.get("free_text") and "_free" not in answers:
        job.update("Je lis ta demande…", force=True)
        answers["_free"] = interpret_free_text(answers["free_text"])
    for s_ in sound_answers(answers):
        if s_.get("note") and "_note" not in s_:
            job.update("Je lis ton message…", force=True)
            s_["_note"] = interpret_free_text(s_["note"])

    intent = build_intent(answers, params)
    if not intent["contexts"]:
        raise ValueError("Choisis au moins un titre pour démarrer")

    job.update("Chargement de ta bibliothèque…", force=True)
    catalog = load_catalog(user_id, params)
    classified = sum(1 for t in catalog["tracks"].values() if t.get("f"))
    if classified < 30:
        raise ValueError("Bibliothèque pas encore analysée — lance la préparation d'abord")
    if sound_answers(answers):
        # Regroupement des titres choisis : il faut le catalogue (leurs sons)
        intent = build_intent(answers, params, catalog, rules_mod.active(user_id))
        if sound_pick:
            sound_pick = next((c for c, sd in intent["seeds"].items() if seed_pick["id"] in sd["ids"]), sound_pick)
            if prev:
                only_context = sound_pick
    if seed_pick and prev and not only_context and not sound_pick:
        from engine.compose import seed_info
        sd = seed_info(catalog, intent.get("seed"), intent["contexts"], intent.get("energy_shift", 0))
        if not sd:
            raise ValueError("Ce titre n'est pas encore analysé : réessaie après la prochaine mise à jour")
        only_context = sd["context"]
        intent["seed"]["context"] = only_context
        answers["seed"]["context"] = only_context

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

    def compose(soft=None):
        banned = {"*": set(skip)} if skip else {}
        return compose_day(catalog, run_intent, params, seed=seed, today_used=today_used,
                           today_artists=today_artists, today_themes=today_themes, banned=banned, soft=soft)
    plans = compose()
    sp = Spotify(get_valid_token(user_id))

    # Découverte dynamique : si une playlist du jour manque de titres à te
    # faire découvrir dans SON style et SON contexte, on en cherche maintenant.
    if max([intent["discovery"]] + list((intent.get("discovery_by_ctx") or {}).values())) >= 0.35:
        gaps = _discovery_gaps(plans, catalog, params, intent)
        if gaps:
            job.update("Je cherche des découvertes pour " + ", ".join(
                f"« {intent['seeds'][c]['label']} »" if c in (intent.get("seeds") or {}) else CONTEXTS[c]["label"]
                for c, _, _ in gaps) + "…", force=True)
            if _fetch_discoveries(sp, user_id, catalog, gaps, answers, intent):
                catalog = load_catalog(user_id, params)
                plans = compose()

    # Règles personnelles : vérification par l'IA. Un titre contraire est
    # freiné (remplacé s'il y a mieux), jamais un titre de départ, et une
    # règle que ce titre contredit ne compte pas pour sa playlist (5.17)
    checks = {}
    if active_rules:
        job.update("Je vérifie tes règles…", force=True)
        viol = rules_mod.verify(plans, active_rules, catalog["tracks"])
        by_ctx = {p["context"]: p for p in plans}
        keep = []
        for v in viol:
            p = by_ctx.get(v["context"]) or {}
            seeds = set((p.get("seed") or {}).get("ids") or []) if not (p.get("seed") or {}).get("auto") else set()
            if v["track_id"] in seeds:
                continue
            if seeds:
                still = {r["id"] for r in rules_mod.R.waived_for([catalog["tracks"][i] for i in seeds
                                                                  if i in catalog["tracks"]], active_rules)}
                if v["rule_id"] not in still:
                    continue
            keep.append(v)
        viol = keep
        if viol:
            soft = {}
            for v in viol:
                soft.setdefault(v["context"], set()).add(v["track_id"])
            plans = compose(soft)
        for p in plans:
            now_in = set(p["tracks"])
            removed = [{"name": catalog["tracks"][v["track_id"]]["name"],
                        "artist": (catalog["tracks"][v["track_id"]]["artist_names"] or [""])[0], "why": v["why"]}
                       for v in viol if v["context"] == p["context"] and v["track_id"] not in now_in]
            checks[p["context"]] = {"rules": len(active_rules), "removed": removed}

    # Ce qu'il faut pour recalculer un remplaçant plus tard (correction depuis la playlist)
    run_intent_public = {k: v for k, v in run_intent.items() if k != "rules"}
    gen_id = uuid.uuid4().hex
    now = now_iso()
    execute("""INSERT INTO generations (id, user_id, day, mode, answers, intent, status, attempt, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, 'running', ?, ?, ?)""",
            (gen_id, user_id, day, mode, jdumps(answers), jdumps(intent), attempt, now, now))

    # Emplacements Spotify fixes : on renomme et remplit, on ne supprime plus
    slot_rows = fetchall("""SELECT spotify_id, day, context, name, status, updated_at FROM managed_playlists
                            WHERE user_id = ? AND status IN ('active', 'free')""", (user_id,))
    by_sid = {r["spotify_id"]: r for r in slot_rows}
    n_slots = max(params.get("slots", 5), params["max_playlists"])
    sa = assign_slots(slot_rows, [p["context"] for p in plans if p["tracks"]], day, n_slots,
                      full=not only_context)
    results, errors = [], []

    for plan in plans:
        ctx = plan["context"]
        job.update(f"Synchronisation Spotify : {plan['label']}…", force=True)
        if not plan["tracks"]:
            errors.append(f"{plan['label']} : aucun morceau compatible")
            continue
        # Les emplacements sont réutilisés d'un jour à l'autre : pas de date
        # dans le nom (elle est dans la description)
        name = plan["label"]
        desc = _description(plan, day)
        sid, created = sa["assign"].get(ctx), False
        prev_row = by_sid.get(sid) if sid else None
        try:
            if sid:
                try:
                    sp.update_details(sid, name=name, description=desc)
                    sp.replace_items(sid, plan["tracks"])
                except SpotifyError as e:
                    if e.status != 404:
                        raise
                    # Supprimée à la main dans Spotify : on en recrée une
                    execute("UPDATE managed_playlists SET status = 'gone', deleted_at = ? WHERE spotify_id = ?",
                            (now_iso(), sid))
                    sid, prev_row = None, None
            if not sid:
                pl = sp.create_playlist(user_id, name, desc)
                sid, created = pl["id"], True
                # Enregistré AVANT d'ajouter les morceaux : si la suite échoue,
                # la playlist reste identifiée comme nôtre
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
        same = prev_row is not None and prev_row["day"] == day and prev_row["context"] == ctx \
            and prev_row["status"] == "active"
        execute("""UPDATE managed_playlists SET name = ?, day = ?, context = ?, status = 'active', generation_id = ?,
                   duration_ms = ?, track_ids = ?, explain = ?, sync_status = ?, updated_at = ?,
                   regen_count = CASE WHEN ? = 1 THEN regen_count + 1 ELSE 0 END
                   WHERE spotify_id = ?""",
                (name, day, ctx, gen_id, plan["duration_ms"], jdumps(plan["tracks"]),
                 jdumps({**{k: plan.get(k) for k in ("explain", "mix", "targets", "theme", "theme_masses", "warnings",
                                                     "musts", "pool_size", "families", "diag", "moments")},
                         "from": plan.get("seed"),
                         "rules": checks.get(ctx), "intent": run_intent_public, "seed": seed}),
                 sync, now_iso(), 1 if same else 0, sid))
        execute("DELETE FROM proposals WHERE user_id = ? AND playlist_id = ? AND day = ?", (user_id, sid, day))
        executemany("""INSERT INTO proposals (user_id, playlist_id, track_id, day, proposed_at, category, position, context)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
                    [(user_id, sid, tid, day, now_iso(), plan["explain"][tid]["cat"], i, ctx)
                     for i, tid in enumerate(plan["tracks"])])
        results.append({"context": ctx, "name": name, "spotify_id": sid, "tracks": len(plan["tracks"]),
                        "minutes": round(plan["duration_ms"] / 60000), "warnings": plan["warnings"],
                        "mix": plan["mix"], "theme": plan["theme"], "created": created,
                        **({"cover": (catalog["tracks"].get(plan["seed"]["id"]) or {}).get("cover_url")}
                           if plan.get("seed") and plan["seed"].get("kind") == "track" else {})})

    # Emplacements dont on n'a plus besoin : vidés et renommés, pas supprimés
    removed = []
    for sid in sa["free"]:
        row = by_sid[sid]
        try:
            sp.replace_items(sid, [])
            sp.update_details(sid, name=FREE_NAME, description=FREE_DESC)
            execute("""UPDATE managed_playlists SET status = 'free', context = '', name = ?, track_ids = '[]',
                       duration_ms = 0, updated_at = ? WHERE spotify_id = ?""", (FREE_NAME, now_iso(), sid))
            if row["day"] == day:
                removed.append(row["name"])
        except SpotifyError as e:
            if e.status == 404:
                execute("UPDATE managed_playlists SET status = 'gone', deleted_at = ? WHERE spotify_id = ?",
                        (now_iso(), sid))
            else:
                logger.warning("Could not free slot %s: %s", sid, e)

    # Anciennes playlists quotidiennes au-delà du nombre d'emplacements
    # (héritage d'avant les slots) : supprimées une fois pour toutes
    expired = []
    if sa["extra"]:
        job.update("Rangement des anciennes playlists…", force=True)
    for sid in sa["extra"]:
        row = by_sid[sid]
        if _delete(sp, row, "expired"):
            expired.append(row["name"])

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


def _auto_sounds(user_id: str, day: str, n: int = 2) -> list:
    """« Fais-moi confiance » : les premières propositions du jour."""
    from daily.seeds import suggest
    return [{"id": s["id"], "label": s["label"]} for s in suggest(user_id, day)[:n]]


def _discovery_gaps(plans, catalog, params, intent) -> list:
    """[(contexte, thème, nombre voulu)] pour les playlists où le pool ne
    contient pas assez de découvertes compatibles (contexte + style)."""
    gaps = []
    for p in plans:
        d = (intent.get("discovery_by_ctx") or {}).get(p["context"], intent["discovery"])
        if d < 0.35:
            continue
        n_tracks = max(10, len(p["tracks"]))
        tg = category_targets(d, params["novelty_factor"].get(p["context"], 0.8))
        needed = max(2, round((tg["new_artist"] + tg["deep_cut"]) * n_tracks))
        avail = 0
        for t in catalog["tracks"].values():
            if t["liked"] or not t.get("f") or not t.get("disc"):
                continue
            if theme_coherence(t["f"], p["theme"]) < params["coherence_floor"]:
                continue
            if is_sound(p["context"]) or context_fit(t["f"], p["context"])[0] >= params["fit_threshold"]:
                avail += 1
        if avail < 2 * needed:
            gaps.append((p["context"], p["theme"], min(12, 2 * needed - avail + 2)))
    return gaps[:3]


def _fetch_discoveries(sp, user_id, catalog, gaps, answers, intent=None) -> int:
    extra = (answers.get("_free") or {}).get("summary") or ""
    seeds = (intent or {}).get("seeds") or {}

    def one(g):
        ctx, theme, n = g
        try:
            if ctx in seeds:
                # Autour d'un titre : de proche en proche à partir de son artiste
                return discovery.around(sp, user_id, catalog, seeds[ctx]["id"], n)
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
