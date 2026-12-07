"""Playlists depuis un titre (5.21).

Le point d'entrée pour créer une playlist qui dure : tu pars d'un titre (de ta
bibliothèque ou de n'importe où sur Spotify), tu règles quelques curseurs, et
Musester construit autour, d'abord dans la scène du titre. Ces playlists sont
gardées (statut « kept ») jusqu'à ce que tu les supprimes, à côté des
playlists du jour qui, elles, changent chaque matin. Elles remplacent les
anciennes « permanentes », qui partaient d'une phrase et tombaient à côté.

Réglages :
- minutes : durée visée (30 à 300) ;
- scene : « strict » (la scène du titre), « near » (et ses voisines, par
  défaut), « open » (le son d'abord) ;
- discovery : « comfort » (tes titres), « balanced », « explore » ;
- popularity : « any », « underground », « known » ;
- energy : -1 / 0 / +1 par rapport au titre ;
- vocals : « any », « vocal », « fewer », « instrumental » ;
- note : message libre (« rock doux », « pour coder la nuit »), interprété
  par l'IA ; les réglages explicites priment sur ce qu'elle en déduit.
"""
import logging
import random
import uuid
from datetime import date

from daily import rules as rules_mod
from daily.generate import build_intent, _description
from daily.naming import name_plans
from daily.questions import interpret_free_text
from db import fetchall, fetchone, execute, executemany
from engine.compose import compose_day, short_title
from engine.data import load_catalog
from engine.params import merged
from engine.vocab import DISCOVERY_LEVELS, FAMILY_FR
from services.auth import get_valid_token
from services.spotify import Spotify, SpotifyError
from util import jdumps, jloads, now_iso, settings_get

logger = logging.getLogger(__name__)

LANG_FR = {"fr": "français", "en": "anglais", "es": "espagnol", "de": "allemand", "it": "italien", "pt": "portugais",
           "ja": "japonais", "ko": "coréen", "ru": "russe", "ar": "arabe"}

MOOD_FR = {"epic": "épique", "melancholic": "mélancolique", "euphoric": "euphorique", "nostalgic": "nostalgique",
           "aggressive": "rageuse", "peaceful": "paisible", "romantic": "romantique", "dreamy": "rêveuse",
           "dark": "sombre", "uplifting": "lumineuse", "playful": "enjouée", "tense": "tendue", "groovy": "groovy",
           "triumphant": "triomphante", "introspective": "introspective", "festive": "festive", "warm": "chaleureuse",
           "mysterious": "mystérieuse"}

DEFAULTS = {"minutes": 90, "scene": "near", "discovery": "balanced", "popularity": "any",
            "energy": 0, "vocals": "any", "note": ""}
CHOICES = {"scene": ("strict", "near", "open", "any"), "discovery": ("comfort", "balanced", "explore", "adventure"),
           "popularity": ("any", "underground", "known"), "vocals": ("any", "vocal", "fewer", "instrumental")}


def clean_settings(raw: dict) -> dict:
    s = dict(DEFAULTS)
    raw = raw or {}
    for k, opts in CHOICES.items():
        if raw.get(k) in opts:
            s[k] = raw[k]
    try:
        s["minutes"] = max(30, min(300, int(raw.get("minutes", s["minutes"]))))
    except (TypeError, ValueError):
        pass
    try:
        s["energy"] = max(-1, min(1, int(raw.get("energy", 0))))
    except (TypeError, ValueError):
        pass
    s["note"] = str(raw.get("note") or "").strip()[:200]
    return s


def ensure_track(sp, user_id: str, tid: str):
    """Un titre pris n'importe où sur Spotify : enregistré, ajouté au pool
    (source « seed ») et classé par l'IA tout de suite. L'analyse audio
    suivra la nuit ; d'ici là, sa fiche et sa scène suffisent."""
    if fetchone("SELECT 1 AS x FROM track_ai WHERE track_id = ?", (tid,)):
        if not fetchone("""SELECT 1 AS x FROM library WHERE user_id = ? AND track_id = ? AND removed_at IS NULL
                           UNION SELECT 1 FROM discovery WHERE user_id = ? AND track_id = ? AND status = 'active'""",
                        (user_id, tid, user_id, tid)):
            _add_to_pool(user_id, tid)
        return
    from ingest import library, classify
    got = sp.tracks([tid])
    if not got:
        raise ValueError("Titre introuvable sur Spotify")
    library.store_tracks(got)
    _add_to_pool(user_id, tid)
    row = fetchone("SELECT id, name, artist_ids, artist_names, album_name, release_date, duration_ms, isrc "
                   "FROM tracks WHERE id = ?", (tid,))
    row["artist_ids"], row["artist_names"] = jloads(row["artist_ids"], []), jloads(row["artist_names"], [])
    classify.classify([row])
    try:
        from engine.scene import map_subgenres
        ai = fetchone("SELECT data FROM track_ai WHERE track_id = ?", (tid,))
        map_subgenres([(jloads(ai["data"], {}) or {}).get("subgenre")] if ai else [])
    except Exception as e:
        logger.warning("scene of seed failed: %s", e)


def _add_to_pool(user_id, tid):
    execute("""INSERT INTO discovery (user_id, track_id, source, reason, seed, quality, status, added_at, status_at)
               VALUES (?, ?, 'seed', 'Titre de départ', NULL, 0.7, 'active', ?, ?)
               ON CONFLICT (user_id, track_id) DO UPDATE SET status = 'active', status_at = excluded.status_at""",
            (user_id, tid, now_iso(), now_iso()))


def grow_scene(job, sp, user_id: str, tid: str, settings: dict) -> int:
    """Peu de titres connus dans la scène du titre : on en cherche tout de
    suite (plutôt qu'une playlist raccourcie en attendant la nuit).
    « Le son d'abord » (5.25) : si tu as écrit ce que tu veux (« planant »)
    ou si le titre est presque seul dans sa scène, l'IA cherche des artistes
    qui y répondent en gardant quelque chose de son son, tous genres
    confondus : c'est là que la découverte sert le plus."""
    from ingest import scene_fill
    try:
        params = merged(settings_get(user_id).get("engine"))
        catalog = load_catalog(user_id, params)
        # Un thème (« Noël ») : ses titres, cherchés sur Spotify (5.36)
        note0 = note_of(settings) if settings["note"] else {}
        if note0.get("theme"):
            from daily import theme
            if theme.find_tracks(sp, user_id, note0, job, request=settings["note"],
                                 style=theme.style_of(catalog["tracks"].get(tid), note0)):
                catalog = load_catalog(user_id, params)
        voice = scene_fill.VOICE_ASK.get(settings["vocals"], "")
        if settings["scene"] in ("open", "any"):
            alone = scene_fill.shortfall(catalog, tid, settings["minutes"], "near")
            ask = ", ".join(x for x in (settings["note"], voice) if x)
            if not ask and alone < 10:
                return 0
            artists = scene_fill.open_artists(catalog, tid, ask, settings["popularity"])
            got = scene_fill.widen(sp, user_id, catalog, tid, 24, settings["popularity"], job=job,
                                   artists=artists, source="open")
        else:
            got = []
            short = scene_fill.shortfall(catalog, tid, settings["minutes"], settings["scene"])
            if short:
                got = scene_fill.widen(sp, user_id, catalog, tid, min(45, short), settings["popularity"], job=job)
            # Ce que tu demandes (message, voix) que la scène n'a pas en
            # assez de titres : artistes de la scène qui y répondent (5.27).
            # Une scène bien fournie peut n'avoir presque rien de « planant »
            note = note_of(settings)
            ask = ", ".join(x for x in (settings["note"], voice) if x)
            vshort = scene_fill.request_shortfall(load_catalog(user_id, params) if got else catalog, tid,
                                                  settings["minutes"], settings["scene"], note) if ask else 0
            if vshort:
                artists = scene_fill.scene_ask_artists(catalog, tid, ask, settings["popularity"])
                got += scene_fill.widen(sp, user_id, catalog, tid, min(30, vshort), settings["popularity"],
                                        job=job, artists=artists, source="scene")
        if got:
            from engine.data import invalidate
            invalidate(user_id)
        return len(got)
    except Exception as e:
        logger.warning("grow scene failed: %s", e)
        return 0


def _interpret(s: dict) -> dict:
    """Message + réglages explicites (qui priment) → ce qui est demandé."""
    nt = dict(interpret_free_text(s["note"]) or {}) if s["note"] else {}
    if s["popularity"] != "any":
        nt["popularity"] = s["popularity"]
    if s["vocals"] != "any":
        nt["vocals"] = s["vocals"]
    if s["energy"]:
        nt["energy_shift"] = s["energy"]
        nt["calm"] = s["energy"] < 0 or bool(nt.get("calm"))
    return nt


def note_of(s: dict) -> dict:
    """La même demande, sous la forme qu'utilise le moteur (plan_note)."""
    from engine.compose import clean_note
    return clean_note(_interpret(s))


def compose_one(user_id: str, tid: str, settings: dict, catalog=None, params=None, rnd=None, previous=None,
                name: bool = False, removed=None, score_theme: bool = True):
    """→ (plan, intent public, settings) sans rien écrire."""
    params = params or merged(settings_get(user_id).get("engine"))
    catalog = catalog or load_catalog(user_id, params)
    # La durée que tu demandes fait foi
    params = {**params, "min_minutes": min(params["min_minutes"], settings["minutes"])}
    t = catalog["tracks"].get(tid)
    if not t or not t.get("f"):
        raise ValueError("Ce titre n'est pas encore classé : réessaie dans un instant")
    s = settings
    nt = _interpret(s)
    sound = {"id": tid, "label": short_title(t["name"]), "solo": True,
             **({"note": s["note"]} if s["note"] else {}), **({"_note": nt} if nt else {})}
    rules = rules_mod.active(user_id)
    intent = build_intent({"sounds": [sound]}, params, catalog, rules)
    ctx = intent["contexts"][0]
    intent["discovery"] = DISCOVERY_LEVELS.get(s["discovery"], 0.4)
    intent["durations"] = {ctx: s["minutes"]}
    intent["seeds"][ctx]["scene"] = s["scene"]
    intent["rules"] = rules
    # Pas les mêmes titres que tes playlists du jour et celles créées aujourd'hui
    today_used, today_artists = {}, {}
    for r in fetchall("""SELECT track_ids FROM managed_playlists WHERE user_id = ? AND
                         ((status = 'active' AND day = ?) OR (status = 'kept' AND created_at >= ?))""",
                      (user_id, date.today().isoformat(), date.today().isoformat())):
        for x in jloads(r["track_ids"], []):
            today_used[x] = today_used.get(x, 0) + 1
    seed_n = rnd if rnd is not None else random.randrange(1 << 30)
    nt_ctx = (intent.get("notes") or {}).get(ctx) or {}
    if nt_ctx.get("theme"):
        from daily import theme
        nt_ctx["theme_ids"] = [x for x in theme.known_ids(user_id, nt_ctx["theme"]) if x in catalog["tracks"]]

    def run():
        return compose_day(catalog, intent, params, seed=seed_n, today_used=dict(today_used),
                           today_artists=dict(today_artists),
                           previous={ctx: set(previous or ())}, banned={ctx: set(removed or ())})
    plans = run()
    plan = next((p for p in plans if p["context"] == ctx), None)
    if plan and nt_ctx.get("theme") and score_theme:
        # Thème : l'IA note les candidats, puis on recompose avec ces notes
        # (un titre n'est remplacé que par mieux, jamais pour remplacer)
        # Jusqu'à trois tours : ce qui entre au tour suivant est noté à son tour
        from daily import theme
        for _ in range(3):
            got = nt_ctx.get("theme_scores") or {}
            todo = [x for x in plan["tracks"] + plan.get("candidates", []) + nt_ctx.get("theme_ids", [])
                    if x not in got]
            if got and not any(x not in got for x in plan["tracks"]):
                break
            sc = theme.score(catalog["tracks"], todo, nt_ctx["theme"], s["note"], theme.style_of(t, nt_ctx))
            if not sc:
                break
            nt_ctx["theme_scores"] = {**got, **sc}
            plans = run()
            plan = next((p for p in plans if p["context"] == ctx), None)
            if not plan:
                break
    if not plan or not plan["tracks"]:
        raise ValueError("Pas assez de titres autour de celui-ci pour l'instant")
    if name:
        name_plans([plan], catalog["tracks"])
    public = {k: v for k, v in intent.items() if k != "rules"}
    # Les notes du thème restent : un remplaçant doit aussi y coller (5.39)
    return plan, public


def _explain(plan, intent_public, settings, tid):
    return {**{k: plan.get(k) for k in ("explain", "mix", "targets", "theme", "theme_masses", "warnings",
                                         "musts", "pool_size", "families", "diag", "moments")},
            "from": plan.get("seed"), "intent": intent_public, "settings": settings, "seed_id": tid,
            "understood": understood(intent_public, settings)}


def understood(intent_public: dict, settings: dict) -> list:
    """Ce que Musester a compris de tes réglages et de ton message, en mots,
    pour que tu puisses corriger si c'est à côté."""
    out = []
    note = next(iter((intent_public.get("notes") or {}).values()), {}) or {}
    fams = note.get("prefer_families") or []
    if fams:
        from engine.vocab import FAMILY_FR
        out.append(" / ".join(FAMILY_FR.get(f, f) for f in fams))
    if note.get("popularity") == "underground":
        out.append("artistes peu connus")
    elif note.get("popularity") == "known":
        out.append("titres connus")
    if note.get("theme"):
        out.append(f"thème : {note['theme']}")
    if (note.get("energy_max") or 5) <= 2:
        out.append("très calme")
    elif note.get("calm"):
        out.append("doux")
    elif (note.get("energy_shift") or 0) > 0 or (note.get("energy_min") or 0) >= 4:
        out.append("plus d'énergie")
    if note.get("era_from"):
        a, b = note["era_from"], note.get("era_to") or note["era_from"]
        out.append(f"années {str(a)[2:]}" if b - a <= 10 and a % 10 == 0 else f"{a}–{b}")
    if note.get("languages"):
        out.append("chanté en " + ", ".join(LANG_FR.get(l, l) for l in note["languages"]))
    if note.get("genre_free") and settings["scene"] != "any":
        out.append("le style passe après ta demande")
    if note.get("dance"):
        out.append("pour danser")
    from engine.vocab import VIBES
    moods = [MOOD_FR[m] for m in note.get("moods") or [] if m in MOOD_FR]
    if note.get("vibe") not in (None, "auto") and note["vibe"] in VIBES and not moods:
        out.append(VIBES[note["vibe"]].lower())
    if moods:
        out.append("humeur " + ", ".join(dict.fromkeys(moods)))
    if note.get("vocals") == "instrumental":
        out.append("sans paroles")
    elif note.get("vocals") == "fewer":
        out.append("peu de chant")
    elif note.get("vocals") == "vocal":
        out.append("chanté")
    out.append({"strict": "la scène du titre", "near": "sa scène et ses voisines", "open": "le son avant tout",
                "any": "tous styles"}[settings["scene"]])
    out.append({"comfort": "mes titres", "balanced": "quelques découvertes",
                "explore": "moitié découvertes", "adventure": "surtout des découvertes"}[settings["discovery"]])
    return out


def create(job, user_id: str, tid: str, raw_settings: dict) -> dict:
    settings = clean_settings(raw_settings)
    sp = Spotify(get_valid_token(user_id))
    job.update("Préparation du titre…", force=True)
    ensure_track(sp, user_id, tid)
    grow_scene(job, sp, user_id, tid, settings)
    job.update("Composition autour du titre…", force=True)
    plan, ip = compose_one(user_id, tid, settings, name=True)
    job.update("Création sur Spotify…", force=True)
    name, desc = plan["label"], _description(plan)
    pl = sp.create_playlist(user_id, name, desc)
    sid = pl["id"]
    now = now_iso()
    execute("""INSERT INTO managed_playlists (spotify_id, user_id, day, context, name, status, generation_id, regen_count,
               created_at, updated_at, sync_status) VALUES (?, ?, ?, ?, ?, 'kept', ?, 0, ?, ?, 'pending')""",
            (sid, user_id, date.today().isoformat(), plan["context"], name, uuid.uuid4().hex, now, now))
    sp.replace_items(sid, plan["tracks"])
    _store(user_id, sid, plan, ip, settings, tid, name)
    return {"spotify_id": sid, "name": name, "tracks": len(plan["tracks"]),
            "minutes": round(plan["duration_ms"] / 60000)}


def refresh(job, user_id: str, sid: str, raw_settings: dict = None) -> dict:
    """Recompose (mêmes réglages ou nouveaux) dans la même playlist Spotify."""
    row = fetchone("SELECT * FROM managed_playlists WHERE spotify_id = ? AND user_id = ? AND status = 'kept'",
                   (sid, user_id))
    if not row:
        raise LookupError("Playlist introuvable")
    ex = jloads(row["explain"], {}) or {}
    settings = clean_settings({**(ex.get("settings") or {}), **(raw_settings or {})})
    tid = ex.get("seed_id")
    sp = Spotify(get_valid_token(user_id))
    grow_scene(job, sp, user_id, tid, settings)
    job.update("Composition autour du titre…", force=True)
    # « Pas ici » : retirés de cette playlist, ils n'y reviennent pas
    removed = (jloads(row["explain"], {}) or {}).get("removed") or []
    # Les deux versions d'avant reculent (5.34) : sinon la 3e revenait à la 1re
    earlier = [jloads(row["track_ids"], [])] + list(ex.get("earlier") or [])[:2]
    plan, ip = compose_one(user_id, tid, settings, previous=[t for v in earlier for t in v], name=True,
                           removed=removed)
    name = plan["label"]
    try:
        sp.update_details(sid, name=name, description=_description(plan))
        sp.replace_items(sid, plan["tracks"])
    except SpotifyError as e:
        if e.status == 404:
            execute("UPDATE managed_playlists SET status = 'gone', deleted_at = ? WHERE spotify_id = ?", (now_iso(), sid))
            raise LookupError("Cette playlist a été supprimée dans Spotify")
        raise
    _store(user_id, sid, plan, ip, settings, tid, name, removed, earlier)
    return {"spotify_id": sid, "name": name, "tracks": len(plan["tracks"])}


def _store(user_id, sid, plan, ip, settings, tid, name, removed=(), earlier=()):
    day = date.today().isoformat()
    execute("""UPDATE managed_playlists SET name = ?, context = ?, duration_ms = ?, track_ids = ?, explain = ?,
               sync_status = 'ok', updated_at = ? WHERE spotify_id = ?""",
            (name, plan["context"], plan["duration_ms"], jdumps(plan["tracks"]),
             jdumps({**_explain(plan, ip, settings, tid), "removed": sorted(removed), "earlier": list(earlier)}),
             now_iso(), sid))
    execute("DELETE FROM proposals WHERE user_id = ? AND playlist_id = ? AND day = ?", (user_id, sid, day))
    executemany("""INSERT INTO proposals (user_id, playlist_id, track_id, day, proposed_at, category, position, context)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
                [(user_id, sid, x, day, now_iso(), plan["explain"][x]["cat"], i, plan["context"])
                 for i, x in enumerate(plan["tracks"])])


def delete(user_id: str, sid: str):
    row = fetchone("SELECT spotify_id FROM managed_playlists WHERE spotify_id = ? AND user_id = ? AND status = 'kept'",
                   (sid, user_id))
    if not row:
        raise LookupError("Playlist introuvable")
    try:
        Spotify(get_valid_token(user_id)).delete_playlist(sid)
    except SpotifyError as e:
        logger.warning("unfollow %s failed: %s", sid, e)
    execute("UPDATE managed_playlists SET status = 'deleted', deleted_at = ? WHERE spotify_id = ?", (now_iso(), sid))
