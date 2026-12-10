"""Génération du jour : intentions → moteur → synchronisation Spotify →
historique. Idempotent : régénérer réutilise les playlists Spotify du jour
(contenu remplacé), ne crée jamais de doublon.
"""
import hashlib
import logging
import uuid
from datetime import date

from daily import pipeline, rules as rules_mod
from daily.naming import name_plans
from daily.questions import habits, interpret_free_text, ENERGY_SHIFT, TIME_MINUTES
from db import fetchall, fetchone, execute, executemany
from engine.compose import compose_day, CATEGORY_FR
from engine.data import load_catalog
from engine.params import merged
from engine.slots import assign_slots, FREE_NAME, FREE_DESC
from engine.vocab import DISCOVERY_LEVELS, CONTEXTS, FAMILY_FR, SOUND_CONTEXTS
from services.auth import get_valid_token
from services.spotify import Spotify, SpotifyError
from util import jloads, jdumps, now_iso, settings_get

logger = logging.getLogger(__name__)

DAY_PREFIX = "Jour · "  # devant le nom Spotify des playlists du jour (5.37)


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
        contexts = []
    intent = {
        "contexts": contexts,
        "vibe": "auto",
        "discovery": DISCOVERY_LEVELS.get(answers.get("discovery"), 0.4),
        "universes": [],
        "avoid_universes": [], "energy_shift": ENERGY_SHIFT.get(answers.get("energy"), 0), "durations": {},
        "avoid_families": [f for f in (answers.get("avoid") or []) if f in FAMILY_FR],
    }
    # Temps d'écoute prévu : allonge ou raccourcit toutes les playlists du jour
    tm = TIME_MINUTES.get(answers.get("time"))
    if tm:
        for c in contexts:
            intent["durations"][c] = max(params["min_minutes"], min(300, tm))
    if sounds:
        # (sans index de scène, rien pour juger la proximité : ouvert comme avant)
        from engine.scene import build_index
        sidx = build_index(catalog) if catalog else {}
        scene_known = bool(sidx.get("has_graph") or sidx.get("has_scenes"))
        intent["seeds"] = {c: {"kind": "track", "id": g[0]["id"], "label": g[0].get("label") or "",
                               "ids": [s["id"] for s in g], "labels": [s.get("label") or "" for s in g],
                               **({"note": g[0]["note"]} if g[0].get("note") else {}),
                               **({"solo": True} if g[0].get("solo") else {}),
                               # Même réglage de scène que la recherche (pipeline.recipe) et
                               # qu'une playlist depuis un titre (5.53) : composées en
                               # « ouvert », les playlists du jour laissaient entrer les
                               # scènes voisines en nombre (metalcore autour d'OOMPH!)
                               **({"scene": "near"} if scene_known else {})}
                           for c, g in zip(contexts, groups)}
        # Message propre à une playlist : ajuste SON son seulement
        notes = {}
        for c, g in zip(contexts, groups):
            nt = g[0].get("_note") or {}
            if nt:
                from engine.compose import clean_note
                notes[c] = clean_note(nt)
        # « Underground », « planant » dits en fin de questions : valent pour
        # toutes les playlists qui n'ont pas leur propre message
        # (5.36) toute la demande du texte libre, pas seulement deux champs
        from engine.compose import clean_note
        fr = answers.get("_free") or {}
        glob = {k: v for k, v in clean_note(fr).items()
                if k not in ("energy_shift", "vocals", "calm", "summary") and v not in (None, "any", "auto", [], 0, False, "")}
        if glob:
            for c in contexts:
                n = notes.setdefault(c, {"prefer_families": [], "avoid_families": []})
                for k, v in glob.items():
                    if n.get(k) in (None, "any", "auto", [], 0, False, ""):
                        n[k] = v
        if notes:
            intent["notes"] = notes
    adj = answers.get("_free") or {}
    if adj:
        # Le moment décrit en quelques mots : ajuste le son (voix, calme)
        moment = {k: adj[k] for k in ("vocals", "calm") if adj.get(k) not in (None, "any", False)}
        if moment:
            intent["moment"] = moment
        if adj.get("vibe") and adj["vibe"] != "auto":
            intent["vibe"] = adj["vibe"]
        # Humeurs et « pour danser » (5.34) : agissent sur le choix des titres
        if adj.get("moods"):
            intent["moods"] = list(adj["moods"])[:4]
        if adj.get("dance"):
            intent["dance"] = True
        if adj.get("discovery") in DISCOVERY_LEVELS:
            intent["discovery"] = DISCOVERY_LEVELS[adj["discovery"]]
        intent["universes"] = list(dict.fromkeys(intent["universes"] + adj.get("prefer_universes", [])))
        intent["avoid_universes"] = adj.get("avoid_universes", [])
        if adj.get("energy_shift"):
            intent["energy_shift"] = adj["energy_shift"]
        for d in adj.get("durations", []):
            for c in intent["contexts"]:
                intent["durations"][c] = max(params["min_minutes"], min(300, d["minutes"]))
    # Plusieurs moments décrits (« focus la journée et sport le soir ») : un
    # par playlist, celle qui lui va le mieux, ou une playlist de plus (5.17)
    moments = [m for m in (adj.get("moments") or []) if m.get("context") in CONTEXTS]
    if sounds and catalog and len(moments) >= 2:
        from engine.compose import assign_moments
        # La voix et le calme dits pour toute la journée valent encore pour
        # une playlist à qui aucun moment n'échoit (5.35)
        if intent.get("moment"):
            intent["moment_default"] = intent.pop("moment")
        intent["energy_shift"] = ENERGY_SHIFT.get(answers.get("energy"), 0)
        assign_moments(catalog, intent, moments, params, rules)
    return intent


def _fmt_day(day: str) -> str:
    d = date.fromisoformat(day)
    return d.strftime("%d/%m/%Y")


def _description(plan: dict, day: str = None) -> str:
    mix = plan["mix"]
    parts = [f"{n} {CATEGORY_FR[c].lower()}" for c, n in sorted(mix.items(), key=lambda x: -x[1]) if n]
    from engine.compose import MOMENT_WHEN
    labels = plan["seed"].get("labels") or [plan["seed"]["label"]]
    what = "Autour de " + " et ".join(f"« {l} »" for l in labels)
    if plan.get("moments"):
        what += " · idéale pour " + " ou ".join(MOMENT_WHEN[m] for m in plan["moments"])
    return (f"Musester · {what} · {round(plan['duration_ms'] / 60000)} min · "
            + ", ".join(parts[:4]) + (f" · du {_fmt_day(day)}" if day else ""))


def run(job, user_id: str, day: str, mode: str, answers: dict = None, only_context: str = None) -> dict:
    # Mémoire (5.57) : pas de reconstruction de catalogue en arrière-plan
    # pendant la génération, mémoire rendue au système à la fin
    from engine.data import busy
    with busy():
        return _run(job, user_id, day, mode, answers, only_context)


def _run(job, user_id: str, day: str, mode: str, answers: dict = None, only_context: str = None) -> dict:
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
        answers = habits(user_id, day)
        answers["sounds"] = _auto_sounds(user_id, day)
    elif mode == "again" and prev:
        answers = jloads(prev["answers"], {})
        mode = prev["mode"]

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
    # Regroupement des titres choisis : il faut le catalogue (leurs sons)
    intent = build_intent(answers, params, catalog, rules_mod.active(user_id))
    sp = Spotify(get_valid_token(user_id))

    # Texte du matin et plusieurs playlists : l'IA dit à laquelle il se
    # rapporte (« musiques bretonnes type Matmatah » ne vaut que pour celle
    # de Matmatah) ; il devient alors son message (5.46)
    if answers.get("free_text") and len(intent["contexts"]) > 1 and "_scope" not in answers:
        job.update("Je regarde à quelle playlist ta demande se rapporte…", force=True)
        if _scope_free_text(answers, intent, catalog):
            intent = build_intent(answers, params, catalog, rules_mod.active(user_id))
    request = "" if answers.get("_scope") else (answers.get("free_text") or "").strip()

    # Étape 2 de la chaîne commune (daily/pipeline.py) : thème, scène qui
    # manque de titres, demande que la scène ne sert pas
    requests = {}
    for c, sd in (intent.get("seeds") or {}).items():
        requests[c] = " ; ".join(x for x in ((sd.get("note") or "").strip(), request) if x)
        if only_context and c != only_context:
            continue
        catalog, got = pipeline.gather(job, sp, user_id, params, catalog,
                                       pipeline.recipe(intent, c, params, ask=requests[c]))
        if got:
            intent = build_intent(answers, params, catalog, rules_mod.active(user_id))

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

    # « Refaire » : une playlist du jour partie des mêmes titres revient
    # renouvelée (ses titres actuels reculent)
    # et les titres retirés « pas ici » n'y reviennent pas
    # Les deux versions d'avant reculent aussi (5.34) : sinon la 3e revenait à la 1re
    by_seed, removed_by_seed, earlier_by_seed = {}, {}, {}
    for p in active_today:
        pex = jloads(p["explain"], {}) or {}
        fr = pex.get("from") or {}
        key = frozenset(fr.get("ids") or ([fr["id"]] if fr.get("id") else []))
        if key:
            cur = jloads(p["track_ids"], [])
            earlier = [cur] + list(pex.get("earlier") or [])[:2]
            by_seed[key] = {t for v in earlier for t in v}
            earlier_by_seed[key] = earlier
            removed_by_seed[key] = set(pex.get("removed") or [])
    previous, removed_here, earlier_here = {}, {}, {}
    for c, sd in (run_intent.get("seeds") or {}).items():
        key = frozenset(sd.get("ids") or [sd.get("id")])
        if by_seed.get(key):
            previous[c] = by_seed[key]
            earlier_here[c] = earlier_by_seed[key]
        if removed_by_seed.get(key):
            removed_here[c] = removed_by_seed[key]

    def compose(cat=None, soft=None):
        banned = {**removed_here, **({"*": set(skip)} if skip else {})}
        return compose_day(cat or catalog, run_intent, params, seed=seed, today_used=today_used,
                           today_artists=today_artists, today_themes=today_themes, banned=banned, soft=soft,
                           previous=previous)
    # Étapes 3 et 4 : composer, puis vérifier (thème noté par l'IA,
    # découvertes qui manquent, règles), comme depuis un titre
    pipeline.prepare_themes(user_id, run_intent, catalog)
    plans = compose()
    plans, catalog, checks = pipeline.refine(job, sp, user_id, params, catalog, run_intent, plans, compose,
                                             requests, active_rules)

    job.update("Je trouve un nom à chaque playlist…", force=True)
    name_plans(plans, catalog["tracks"], request)

    # Ce qu'il faut pour recalculer un remplaçant plus tard (correction depuis la playlist)
    run_intent_public = {k: v for k, v in run_intent.items() if k != "rules"}
    # Les notes du thème restent : un remplaçant doit aussi y coller (5.39)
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
        # dans le nom (elle est dans la description). Préfixe (5.37) : dans
        # Spotify, les playlists du jour se distinguent de celles que tu gardes
        name = DAY_PREFIX + plan["label"]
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
                        (sid, user_id, day, ctx, plan["label"], gen_id, now_iso(), now_iso()))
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
                (plan["label"], day, ctx, gen_id, plan["duration_ms"], jdumps(plan["tracks"]),
                 jdumps({**{k: plan.get(k) for k in ("explain", "mix", "targets", "theme", "theme_masses", "warnings",
                                                     "musts", "pool_size", "families", "diag", "moments")},
                         "from": plan.get("seed"),
                         "rules": checks.get(ctx), "intent": run_intent_public, "seed": seed,
                         "removed": sorted(removed_here.get(ctx, ())),
                         "earlier": earlier_here.get(ctx, [])}),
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


def _scope_free_text(answers: dict, intent: dict, catalog: dict) -> bool:
    """Le texte du matin ne vaut que pour certaines playlists : il devient
    leur message (ajouté au leur s'il y en a un) et ne touche plus les
    autres. → True si la demande a été ainsi restreinte."""
    from daily.questions import scope_free_text
    from engine.vocab import FAMILY_FR as FFR
    ctxs = [c for c in intent["contexts"] if c in (intent.get("seeds") or {})]
    desc = []
    for c in ctxs:
        sd = intent["seeds"][c]
        parts = []
        for tid in sd.get("ids") or [sd["id"]]:
            t = catalog["tracks"].get(tid) or {}
            f = t.get("f") or {}
            parts.append(f"« {t.get('name') or '?'} » de {', '.join((t.get('artist_names') or ['?'])[:2])}"
                         f" ({FFR.get(f.get('family'), f.get('family') or '?')}, {f.get('subgenre') or '?'})")
        desc.append(" + ".join(parts))
    picked = scope_free_text(answers["free_text"], desc)
    if len(picked) == len(ctxs):
        answers["_scope"] = []
        return False
    text = answers["free_text"].strip()
    chosen = {intent["seeds"][ctxs[i]]["id"] for i in picked}
    for s_ in sound_answers(answers):
        if s_["id"] in chosen:
            s_["note"] = f"{s_['note'].strip()} ; {text}" if (s_.get("note") or "").strip() else text
            s_["_note"] = interpret_free_text(s_["note"])
    answers["_scope"] = [intent["seeds"][ctxs[i]]["label"] for i in picked]
    answers["_free"] = {}
    return True


def _auto_sounds(user_id: str, day: str, n: int = 2) -> list:
    """« Fais-moi confiance » : les premières propositions du jour."""
    from daily.seeds import suggest
    return [{"id": s["id"], "label": s["label"]} for s in suggest(user_id, day)[:n]]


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
