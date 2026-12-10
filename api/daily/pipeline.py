"""Une seule chaîne pour créer une playlist (5.46).

Playlists du jour, playlist depuis un titre, « Refaire » : toutes passent
par les mêmes étapes, dans le même ordre. Une étape sans objet est sautée
(pas de message → pas de lecture par l'IA ; pas de thème → pas de notes de
thème ; découverte « mes titres » → pas de découvertes cherchées).

1. Comprendre : le message de la playlist, lu par l'IA (appelant).
2. Chercher (`gather`) : les titres du thème, la scène du titre de départ
   quand elle manque de titres (selon « Sa scène » / « et ses voisines » /
   « le son d'abord »), puis ce que la demande réclame et que la scène n'a pas.
3. Composer (appelant : compose_day).
4. Vérifier (`refine`) : l'IA note chaque titre contre ta demande (thème ou
   toute autre demande écrite), les découvertes qui manquent
   sont cherchées autour du titre, les règles sont vérifiées.
5. Nommer, puis écrire (playlist du jour ou gardée : appelant).

Ce qui différait avant : la playlist du jour cherchait toujours « et ses
voisines » (jamais « Sa scène » ni « le son d'abord »), ne passait pas la
demande à la recherche du thème, et seule elle cherchait des découvertes et
vérifiait les règles ; depuis un titre, l'inverse.
"""
import logging
from concurrent.futures import ThreadPoolExecutor

from db import fetchall
from engine import rules as R
from engine.compose import category_targets, plan_note
from engine.data import reload
from engine.fit import theme_coherence
from ingest import classify, discovery
from util import norm, jloads

logger = logging.getLogger(__name__)


def recipe(intent: dict, ctx: str, params: dict, scene: str = "near", ask: str = "") -> dict:
    """Ce qu'il faut savoir d'une playlist pour chercher ses titres."""
    sd = (intent.get("seeds") or {}).get(ctx) or {}
    return {"ctx": ctx, "seed": sd.get("id"), "label": sd.get("label") or "",
            "scene": sd.get("scene") or scene,
            "minutes": (intent.get("durations") or {}).get(ctx) or params["durations"].get(ctx, 60),
            "ask": (ask or "").strip(), "note": dict(plan_note(intent, ctx) or {})}


def gather(job, sp, user_id: str, params: dict, catalog: dict, rc: dict):
    """Étape 2. → (catalogue, à recharger ou non, nombre de titres ajoutés)."""
    from ingest import scene_fill
    tid, note = rc["seed"], rc["note"]
    seed = catalog["tracks"].get(tid)
    if not seed:
        return catalog, 0
    voice = scene_fill.VOICE_ASK.get(note.get("vocals") or "any", "")
    ask = ", ".join(x for x in (rc["ask"], voice) if x)
    pop = note.get("popularity") or "any"
    minutes, got = rc["minutes"], 0
    try:
        # Thème (« Noël ») : ses titres cherchés sur Spotify (5.36)
        if note.get("theme"):
            from daily import theme
            if theme.find_tracks(sp, user_id, note, job, request=rc["ask"], style=theme.style_of(seed, note)):
                got += 1
                catalog = reload(user_id, params, catalog)
        if rc["scene"] in ("open", "any"):
            # « Le son d'abord » (5.25) : l'IA cherche des artistes qui
            # répondent à la demande en gardant quelque chose du son
            alone = scene_fill.shortfall(catalog, tid, minutes, "near")
            if ask or alone >= 10:
                artists = scene_fill.open_artists(catalog, tid, ask, pop)
                got += len(scene_fill.widen(sp, user_id, catalog, tid, 24, pop, job=job,
                                            artists=artists, source="open"))
        else:
            # Scène peu fournie (petite bibliothèque, niche) : ses titres
            short = scene_fill.shortfall(catalog, tid, minutes, rc["scene"])
            if short:
                if job:
                    job.update(f"Je cherche d'autres titres autour de « {rc['label'] or 'ton titre'} »…", force=True)
                added = scene_fill.widen(sp, user_id, catalog, tid, min(45, short), pop, job=job)
                if added:
                    got += len(added)
                    catalog = reload(user_id, params, catalog)
            # Ce que tu demandes que la scène n'a pas en assez de titres :
            # artistes de la scène qui y répondent (5.27)
            if ask:
                vshort = scene_fill.request_shortfall(catalog, tid, minutes, rc["scene"],
                                                      {"prefer_families": [], "avoid_families": [], **note})
                if vshort:
                    if job:
                        job.update(f"Je cherche des titres qui collent à ta demande pour "
                                   f"« {rc['label'] or 'ta playlist'} »…", force=True)
                    artists = scene_fill.scene_ask_artists(catalog, tid, ask, pop)
                    got += len(scene_fill.widen(sp, user_id, catalog, tid, min(30, vshort), pop, job=job,
                                                artists=artists, source="scene"))
    except Exception as e:
        logger.warning("gather (%s) failed: %s", rc.get("ctx"), e)
    if got:
        from engine.data import invalidate
        invalidate(user_id)
        catalog = reload(user_id, params, catalog)
    return catalog, got


def prepare_themes(user_id: str, intent: dict, catalog: dict) -> dict:
    """Titres déjà trouvés pour chaque thème : en lice dès la composition."""
    from daily import theme
    themed = {c: n for c, n in (intent.get("notes") or {}).items() if n.get("theme")}
    for n in themed.values():
        n["theme_ids"] = [x for x in theme.known_ids(user_id, n["theme"]) if x in catalog["tracks"]]
    return themed


def refine(job, sp, user_id: str, params: dict, catalog: dict, intent: dict, plans: list, recompose,
           requests: dict = None, rules: list = None):
    """Étape 4. recompose(catalog, soft=None) → plans.
    → (plans, catalogue, vérification des règles par playlist)."""
    from daily import theme
    requests = requests or {}
    seeds = intent.get("seeds") or {}
    # Ta demande, vérifiée titre par titre par l'IA (5.49) : un thème
    # (« Noël ») comme toute autre demande écrite (« mélancolique mais pas
    # déprimant », « dessin animé remixé électro »). Les humeurs notées une
    # fois par titre sont trop grossières pour tenir une demande fine
    notes = intent.setdefault("notes", {})
    judged = {}
    for p in plans:
        c = p["context"]
        n = notes.get(c)
        ask = (requests.get(c) or "").strip()
        kinds = []
        if n and n.get("theme"):
            kinds.append(("theme", n))
        if ask and not (n and n.get("theme") and norm(ask) == norm(n["theme"])):
            # Avec un thème aussi (5.55) : le thème juge « est-ce breton ? »,
            # la demande entière juge le reste (« cultes », « des années 90 »)
            n = notes.setdefault(c, {"prefer_families": [], "avoid_families": []})
            n["ask"] = ask[:300]  # gardée avec la playlist : un remplaçant sera vérifié pareil (5.51)
            kinds.append(("ask", n))
        if kinds:
            judged[c] = kinds
    if judged:
        if job:
            job.update("Je vérifie que les titres collent à ta demande…", force=True)
        # Jusqu'à trois tours : ce qui entre au tour suivant est noté à son
        # tour (un titre n'est remplacé que par mieux). Pendant ces tours, un
        # titre pas encore jugé reste en lice (5.58) ; au dernier, ce qui n'a
        # pas été jugé sort
        for _, n in (x for v in judged.values() for x in v):
            n["ask_open"] = True
        rounds = 3
        for r in range(rounds + 1):
            if r == rounds:
                for _, n in (x for v in judged.values() for x in v):
                    n.pop("ask_open", None)
            again = False
            for p in plans:
                for kind, n in judged.get(p["context"], ()):
                    key = "theme_scores" if kind == "theme" else "ask_scores"
                    got = n.get(key) or {}
                    if got and not any(x not in got for x in p["tracks"]):
                        continue
                    todo = [x for x in p["tracks"] + p.get("candidates", []) + n.get("theme_ids", []) if x not in got]
                    if kind == "theme":
                        sd_id = (seeds.get(p["context"]) or {}).get("id")
                        sc = theme.score(catalog["tracks"], todo, n["theme"], requests.get(p["context"], ""),
                                         theme.style_of(catalog["tracks"].get(sd_id), n))
                    else:
                        sc = theme.fit(catalog["tracks"], todo, n["ask"])
                    if sc:
                        n[key] = {**got, **sc}
                        again = True
            if not again and r < rounds:
                # Tout est jugé : dernière composition, sans titre non jugé
                for _, n in (x for v in judged.values() for x in v):
                    n.pop("ask_open", None)
                plans = recompose(catalog)
                break
            plans = recompose(catalog)

    # Découvertes : une playlist qui manque de titres à te faire découvrir
    # dans SON style, on en cherche autour de son titre de départ
    if intent.get("discovery", 0.4) >= 0.35 and sp is not None:
        gaps = discovery_gaps(plans, catalog, params, intent)
        if gaps:
            if job:
                job.update("Je cherche des découvertes pour " + ", ".join(
                    f"« {seeds[c]['label']} »" for c, _, _ in gaps if c in seeds) + "…", force=True)
            if fetch_discoveries(sp, user_id, catalog, gaps, intent):
                catalog = reload(user_id, params, catalog)
                plans = recompose(catalog)

    # Règles personnelles : vérifiées par l'IA. Un titre contraire est
    # freiné (remplacé s'il y a mieux), jamais un titre de départ, et une
    # règle que ce titre contredit ne compte pas pour sa playlist (5.17)
    checks = {}
    if rules:
        from daily import rules as rules_mod
        if job:
            job.update("Je vérifie tes règles…", force=True)
        viol = rules_mod.verify(plans, rules, catalog["tracks"])
        by_ctx = {p["context"]: p for p in plans}
        keep = []
        for v in viol:
            p = by_ctx.get(v["context"]) or {}
            sd = set((p.get("seed") or {}).get("ids") or []) if not (p.get("seed") or {}).get("auto") else set()
            if v["track_id"] in sd:
                continue
            if sd:
                still = {r["id"] for r in R.waived_for([catalog["tracks"][i] for i in sd
                                                         if i in catalog["tracks"]], rules)}
                if v["rule_id"] not in still:
                    continue
            keep.append(v)
        if keep:
            soft = {}
            for v in keep:
                soft.setdefault(v["context"], set()).add(v["track_id"])
            plans = recompose(catalog, soft)
        for p in plans:
            now_in = set(p["tracks"])
            removed = [{"name": catalog["tracks"][v["track_id"]]["name"],
                        "artist": (catalog["tracks"][v["track_id"]]["artist_names"] or [""])[0], "why": v["why"]}
                       for v in keep if v["context"] == p["context"] and v["track_id"] not in now_in]
            checks[p["context"]] = {"rules": len(rules), "removed": removed}
    return plans, catalog, checks


def discovery_gaps(plans, catalog, params, intent) -> list:
    """[(contexte, thème, nombre voulu)] pour les playlists où le pool ne
    contient pas assez de découvertes compatibles (contexte + style)."""
    gaps = []
    for p in plans:
        d = intent["discovery"]
        if d < 0.35 or not p.get("tracks"):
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
            avail += 1
        if avail < 2 * needed:
            gaps.append((p["context"], p["theme"], min(12, 2 * needed - avail + 2)))
    return gaps[:3]


def fetch_discoveries(sp, user_id, catalog, gaps, intent) -> int:
    seeds = intent.get("seeds") or {}

    def one(g):
        ctx, _theme, n = g
        try:
            # Autour du titre de départ : sa scène, de proche en proche
            return discovery.around(sp, user_id, catalog, seeds[ctx]["id"], n)
        except Exception as e:
            logger.warning("discovery around %s failed: %s", ctx, e)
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
        logger.warning("discovery classify failed: %s", e)
        return 0
