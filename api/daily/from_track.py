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
from engine.vocab import DISCOVERY_LEVELS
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
    # Plus de réglage « plus calme / plus intense » (5.58) : partie d'un
    # titre, la playlist est à son image ; une envie se dit dans le message
    s["energy"] = 0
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


def same_song(catalog: dict, tid: str) -> str:
    """tid, ou l'édition de ce morceau présente dans le catalogue (5.49)."""
    if tid in catalog["tracks"]:
        return tid
    from util import norm, norm_title
    row = fetchone("SELECT name, artist_names FROM tracks WHERE id = ?", (tid,))
    names = jloads((row or {}).get("artist_names"), []) if row else []
    if not names:
        return tid
    key = (norm(names[0]), norm_title(row["name"]))
    for x in catalog["tracks"].values():
        if x.get("liked") and x.get("artist_names") and (norm(x["artist_names"][0]), norm_title(x["name"])) == key:
            return x["id"]
    return tid


def build(job, sp, user_id: str, tid: str, settings: dict, previous=None, removed=None, rnd=None):
    """La chaîne commune (daily/pipeline.py) pour une playlist depuis un
    titre : comprendre → chercher → composer → vérifier → nommer.
    → (plan, intent public) sans rien écrire."""
    from engine.data import busy
    with busy():  # mémoire (5.57), comme la génération du jour
        return _build(job, sp, user_id, tid, settings, previous, removed, rnd)


def _build(job, sp, user_id: str, tid: str, settings: dict, previous=None, removed=None, rnd=None):
    from daily import pipeline
    params = merged(settings_get(user_id).get("engine"))
    # La durée que tu demandes fait foi
    params = {**params, "min_minutes": min(params["min_minutes"], settings["minutes"])}
    catalog = load_catalog(user_id, params)
    s = settings
    rules = rules_mod.active(user_id)

    def make_intent(cat):
        t = cat["tracks"].get(tid)
        if not t or not t.get("f"):
            raise ValueError("Ce titre n'est pas encore classé : réessaie dans un instant")
        nt = _interpret(s)
        sound = {"id": tid, "label": short_title(t["name"]), "solo": True,
                 **({"note": s["note"]} if s["note"] else {}), **({"_note": nt} if nt else {})}
        it = build_intent({"sounds": [sound]}, params, cat, rules)
        c = it["contexts"][0]
        it["discovery"] = DISCOVERY_LEVELS.get(s["discovery"], 0.4)
        it["durations"] = {c: s["minutes"]}
        it["seeds"][c]["scene"] = s["scene"]
        it["rules"] = rules
        return it, c

    # Une autre édition d'un titre que tu as liké (single / album, trouvée
    # par la recherche) : le catalogue ne garde que la tienne, on part d'elle
    tid = same_song(catalog, tid)
    # 1-2. Comprendre, chercher
    intent, ctx = make_intent(catalog)
    catalog, got = pipeline.gather(job, sp, user_id, params, catalog,
                                   pipeline.recipe(intent, ctx, params, ask=s["note"]))
    if got:
        intent, ctx = make_intent(catalog)
    if job:
        job.update("Composition autour du titre…", force=True)
    # Pas les mêmes titres que tes playlists du jour et celles créées aujourd'hui
    today_used = {}
    for r in fetchall("""SELECT track_ids FROM managed_playlists WHERE user_id = ? AND
                         ((status = 'active' AND day = ?) OR (status = 'kept' AND created_at >= ?))""",
                      (user_id, date.today().isoformat(), date.today().isoformat())):
        for x in jloads(r["track_ids"], []):
            today_used[x] = today_used.get(x, 0) + 1
    seed_n = rnd if rnd is not None else random.randrange(1 << 30)

    def compose(cat=None, soft=None):
        return compose_day(cat or catalog, intent, params, seed=seed_n, today_used=dict(today_used),
                           today_artists={}, previous={ctx: set(previous or ())},
                           banned={ctx: set(removed or ())}, soft=soft)
    # 3-4. Composer, vérifier (thème, découvertes, règles)
    pipeline.prepare_themes(user_id, intent, catalog)
    plans = compose()
    # Le réglage de voix accompagne ton message quand l'IA le vérifie (5.50) :
    # une voix discrète (Lisa Gerrard) n'est pas toujours notée « chantée »
    ask = s["note"]
    if ask and s.get("vocals") in ("instrumental", "vocal"):
        ask += " ; " + ("sans paroles (instrumental)" if s["vocals"] == "instrumental" else "chanté")
    plans, catalog, checks = pipeline.refine(job, sp, user_id, params, catalog, intent, plans, compose,
                                             {ctx: ask}, rules)
    plan = next((p for p in plans if p["context"] == ctx), None)
    if not plan or not plan["tracks"]:
        raise ValueError("Pas assez de titres autour de celui-ci pour l'instant")
    if checks.get(ctx):
        plan["rules"] = checks[ctx]
    # 5. Nommer
    if job:
        job.update("Je trouve un nom à la playlist…", force=True)
    name_plans([plan], catalog["tracks"])
    public = {k: v for k, v in intent.items() if k != "rules"}
    # Les notes du thème restent : un remplaçant doit aussi y coller (5.39)
    return plan, public


def _explain(plan, intent_public, settings, tid):
    return {**{k: plan.get(k) for k in ("explain", "mix", "targets", "theme", "theme_masses", "warnings",
                                         "musts", "pool_size", "families", "diag", "moments", "rules")},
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
    plan, ip = build(job, sp, user_id, tid, settings)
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
    sp = Spotify(get_valid_token(user_id))
    # Tes ajouts / retraits faits dans Spotify d'abord (5.54) : gardés / respectés
    from daily.playlist_sync import before_write, keep_user_added
    if before_write(user_id, sid, sp):
        row = fetchone("SELECT * FROM managed_playlists WHERE spotify_id = ?", (sid,))
    ex = jloads(row["explain"], {}) or {}
    settings = clean_settings({**(ex.get("settings") or {}), **(raw_settings or {})})
    tid = ex.get("seed_id")
    # « Pas ici » : retirés de cette playlist, ils n'y reviennent pas
    removed = (jloads(row["explain"], {}) or {}).get("removed") or []
    # Les deux versions d'avant reculent (5.34) : sinon la 3e revenait à la 1re
    earlier = [jloads(row["track_ids"], [])] + list(ex.get("earlier") or [])[:2]
    plan, ip = build(job, sp, user_id, tid, settings, previous=[t for v in earlier for t in v], removed=removed)
    user_added = [t for t in ex.get("user_added") or [] if t not in removed]
    if user_added:
        plan["tracks"] = keep_user_added(plan["tracks"], {**ex, "user_added": user_added,
                                                          "_order": jloads(row["track_ids"], [])})
        for t in user_added:
            plan["explain"].setdefault(t, {"cat": "familiar", "why": ["Ajouté par toi dans Spotify"], "reason": "ajout"})
        plan["duration_ms"] = sum((r["duration_ms"] or 200000) for r in fetchall(
            f"SELECT duration_ms FROM tracks WHERE id IN ({','.join('?' * len(plan['tracks']))})", plan["tracks"]))
    name = plan["label"]
    try:
        sp.update_details(sid, name=name, description=_description(plan))
        sp.replace_items(sid, plan["tracks"])
    except SpotifyError as e:
        if e.status == 404:
            execute("UPDATE managed_playlists SET status = 'gone', deleted_at = ? WHERE spotify_id = ?", (now_iso(), sid))
            raise LookupError("Cette playlist a été supprimée dans Spotify")
        raise
    _store(user_id, sid, plan, ip, settings, tid, name, removed, earlier, user_added)
    return {"spotify_id": sid, "name": name, "tracks": len(plan["tracks"])}


def _store(user_id, sid, plan, ip, settings, tid, name, removed=(), earlier=(), user_added=()):
    day = date.today().isoformat()
    execute("""UPDATE managed_playlists SET name = ?, context = ?, duration_ms = ?, track_ids = ?, explain = ?,
               sync_status = 'ok', updated_at = ? WHERE spotify_id = ?""",
            (name, plan["context"], plan["duration_ms"], jdumps(plan["tracks"]),
             jdumps({**_explain(plan, ip, settings, tid), "removed": sorted(removed), "earlier": list(earlier),
                     **({"user_added": list(user_added)} if user_added else {})}),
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
