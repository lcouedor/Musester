"""Agrandir une scène tout de suite (5.23).

Une playlist qui part d'un titre reste dans sa scène ; si Musester connaît peu
de titres de cette scène, elle était plus courte en attendant l'exploration de
la nuit. Désormais, au moment de la créer, on va chercher des titres de la
scène sans attendre :
- les artistes proches du titre de départ, déjà connus en base
  (`artist_related`, récupérés la nuit sur GitHub), et les proches de ces
  proches ; triés selon la notoriété demandée (fans Deezer) ;
- si on n'en connaît pas assez (artiste tout juste ajouté), l'IA nomme les
  artistes de la même scène, retenus comme proches pour la suite ;
- les candidats de l'exploration nocturne autour de ces artistes, pas encore
  repris ;
- pour chaque artiste, ses titres principaux trouvés par la recherche Spotify
  (marche depuis le serveur, contrairement à Deezer).
Les titres trouvés entrent dans les découvertes (source « scene ») et sont
classés par l'IA dans la foulée (paroles + fiche) : ils sont utilisables dans
la playlist qu'on est en train de créer. L'analyse audio suit la nuit.
"""
import logging
import math
from concurrent.futures import ThreadPoolExecutor

import config
from db import fetchall, executemany
from ingest import classify
from ingest.discovery import _Pool, _bad_version
from services import llm
from services.spotify import SpotifyError
from util import jloads, norm, norm_title, now_iso

logger = logging.getLogger(__name__)

AVG_MS = 215000
VOICE_ASK = {"instrumental": "sans paroles (instrumental)", "fewer": "peu de chant (voix discrètes ou rares)",
             "vocal": "chanté"}
CUTS = {"strict": 0.5, "near": 0.3, "open": 0.3}


def shortfall(catalog, seed_tid: str, minutes: int, mode: str = "near") -> int:
    """Combien de titres de la scène manquent pour tenir la durée demandée
    (avec de la marge : tous ne collent pas au son ou au message)."""
    from engine.scene import scene_of
    sc = scene_of(catalog, [seed_tid])
    cut = CUTS.get(mode, 0.3)
    # Un titre que l'analyse audio n'a pas encore écouté compte pour moitié
    # (5.36) : son son est deviné, il colle moins sûrement (petites
    # bibliothèques toutes neuves)
    tracks = catalog["tracks"]
    # Seuls les titres de la scène même (artistes proches, ≥ 0.5) comptent
    # pleinement (5.43) : la famille large du sous-genre (« alternative rap »
    # → Eminem, NF, Kid Cudi) ne remplace pas les vrais proches de Stupeflip
    # (Odezenne, Klub des Loosers, Svinkels), qu'on va alors chercher
    inside = sum((1.0 if (tracks.get(tid) or {}).get("emb") else 0.5) * (1.0 if s >= 0.5 else 0.25)
                 for tid, s in sc.items() if s >= cut and tid != seed_tid)
    return max(0, math.ceil(minutes * 60000 / AVG_MS * 2.0 - inside))


_SYSTEM = """Tu es un spécialiste des scènes musicales. On te donne un titre de départ. Nomme des artistes de SA scène : ceux qu'écoute le même public, qui tournent ou collaborent avec l'artiste, du même mouvement et de la même époque. Pas des artistes du même grand genre mais d'un autre public (Eminem n'est pas de la scène de CORPSE). Si on te demande des artistes peu connus, évite les têtes d'affiche. Pour chaque artiste, donne 2 titres représentatifs (titres officiels exacts, versions studio)."""

_SCHEMA = {
    "type": "object",
    "properties": {"artists": {"type": "array", "items": {
        "type": "object",
        "properties": {"artist": {"type": "string"}, "tracks": {"type": "array", "items": {"type": "string"}}},
        "required": ["artist", "tracks"], "additionalProperties": False}}},
    "required": ["artists"], "additionalProperties": False,
}


_OPEN_SYSTEM = """Tu es un digger musical. On te donne un titre de départ et ce que la personne veut entendre autour (« planant », « en fond pour bosser », « plus doux »…). Nomme des artistes dont la musique correspond à CETTE demande tout en gardant quelque chose du son, de l'humeur ou de la production du titre, même s'ils ne sont pas du même genre ni de la même scène (pour un titre indie rock et « planant » : dream pop, shoegaze doux, ambient pop, post-rock aérien…). Varie les genres voisins, évite les évidences et les têtes d'affiche si on demande des artistes peu connus. Pour chaque artiste, donne 2 titres qui répondent à la demande (titres officiels exacts, versions studio)."""


_SCENE_ASK = """

On te donne aussi une demande (« sans paroles », « peu de chant », « plus doux »…) : ne garde que des artistes de la scène dont la musique y répond, et donne des titres qui y répondent (pour « sans paroles » : des titres instrumentaux ; pour « peu de chant » : voix discrètes, en retrait ou rares)."""


def request_shortfall(catalog, seed_tid: str, minutes: int, mode: str, note: dict) -> int:
    """Combien de titres de la scène manquent qui répondent à ce que tu
    demandes (message, voix) : jugés comme dans la composition."""
    from engine.compose import _note_bonus, note_ok
    from engine.scene import scene_of
    sc = scene_of(catalog, [seed_tid])
    cut = CUTS.get(mode, 0.3)
    seed = catalog["tracks"].get(seed_tid) or {}
    note = {**note, "seed_energy": (seed.get("f") or {}).get("energy") or 3}
    # « Répond » (5.36, pour toute demande) : ce qui se mesure est tenu, et
    # le reste (genres, humeurs) penche en sa faveur. Un titre pas encore
    # écouté par l'analyse audio compte pour moitié : son son est deviné
    inside = 0.0
    for tid, s in sc.items():
        t = catalog["tracks"].get(tid) or {}
        if s >= cut and tid != seed_tid and t.get("f") and note_ok(t["f"], note, t) and _note_bonus(t, note) >= 0:
            inside += (1.0 if t.get("emb") else 0.5) * (1.0 if s >= 0.5 else 0.25)
    return max(0, math.ceil(minutes * 60000 / AVG_MS * 1.5 - inside))


def scene_ask_artists(catalog, seed_tid: str, ask: str, popularity: str = "any", k: int = 14) -> list:
    """Artistes de la scène du titre qui répondent à une demande précise.
    Pas retenus comme proches de l'artiste (5.46) : ils répondent à la
    demande (« musiques bretonnes »), pas à sa scène, et le titre de départ
    d'un groupe n'est pas forcément celui que la demande vise."""
    t = catalog["tracks"].get(seed_tid) or {}
    ai = _ai_artists(t, popularity, k, ask, in_scene=True)
    return [{"name": a["artist"], "titles": a.get("tracks") or []} for a in ai]


def _remember(t: dict, ai: list):
    """Artistes de la scène nommés par l'IA : retenus comme proches (« ai: »)
    pour que la scène les reconnaisse ensuite."""
    a_ids = (t.get("artist_ids") or [])[:1]
    if not a_ids or not ai:
        return
    # « ais: » (5.46) : la scène seule, sans demande ; les anciens « ai: »
    # mêlaient des demandes et ne sont plus lus
    rows = [(a_ids[0], "ais:" + norm(a["artist"]), a["artist"], norm(a["artist"]), 10 + i, None)
            for i, a in enumerate(ai)]
    try:
        executemany("""INSERT INTO artist_related (artist_id, rel_dz, rel_name, rel_norm, rank, nb_fan)
                       VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""", rows)
    except Exception as e:
        logger.warning("store AI scene failed: %s", e)


def _ai_artists(seed: dict, popularity: str, k: int, note: str = "", in_scene: bool = False) -> list:
    f = seed.get("f") or {}
    user = (f"Titre : {seed.get('name')} — {', '.join(seed.get('artist_names') or [])}\n"
            f"Sous-genre : {f.get('subgenre') or '?'} ; humeurs : {', '.join(f.get('moods') or []) or '?'}\n"
            + (f"Demande : {note}\n" if note else "")
            + f"Nombre d'artistes : {k}\n"
            + {"underground": "Artistes peu connus de préférence.", "known": "Artistes connus de préférence."}
            .get(popularity, ""))
    try:
        system = _SYSTEM + _SCENE_ASK if in_scene else _OPEN_SYSTEM if note else _SYSTEM
        out = llm.structured(config.MODEL_DISCOVERY, system, user, _SCHEMA,
                             name="scene_artists" if in_scene or not note else "open_artists")
    except Exception as e:
        logger.warning("scene artists AI failed: %s", e)
        return []
    me = {norm(a) for a in seed.get("artist_names") or []}
    return [a for a in out.get("artists") or [] if a.get("artist") and norm(a["artist"]) not in me][:k]


def scene_artists(catalog, seed_tid: str, popularity: str = "any", k: int = 14) -> list:
    """→ [{"name", "titles": [...]}] : artistes de la scène du titre, les plus
    proches d'abord (ou les moins / plus connus si demandé)."""
    t = catalog["tracks"].get(seed_tid) or {}
    a_ids = (t.get("artist_ids") or [])[:2]
    me = {norm(a) for a in t.get("artist_names") or []}
    if not a_ids:
        return []
    ph = ",".join("?" * len(a_ids))
    first = fetchall(f"""SELECT rel_name, rel_norm, rank, nb_fan FROM artist_related WHERE artist_id IN ({ph})
                         AND rel_dz NOT LIKE ?""", a_ids + ["ai:%"])
    # Un pas plus loin : les proches des proches que tu connais déjà
    by_norm = {}
    for x in catalog["tracks"].values():
        for aid, an in zip(x.get("artist_ids") or [], x.get("artist_names") or []):
            by_norm.setdefault(norm(an), aid)
    hop = [by_norm[r["rel_norm"]] for r in sorted(first, key=lambda r: r["rank"] or 25)[:5] if r["rel_norm"] in by_norm]
    second = []
    if hop:
        ph2 = ",".join("?" * len(hop))
        second = fetchall(f"""SELECT rel_name, rel_norm, rank, nb_fan FROM artist_related
                              WHERE artist_id IN ({ph2}) AND rank <= 8 AND rel_dz NOT LIKE ?""", hop + ["ai:%"])
    cands = {}
    for rows, base in ((first, 0), (second, 30)):
        for r in rows:
            n = r["rel_norm"]
            if n in me:
                continue
            score = base + (r["rank"] or 25)
            if popularity == "underground" and r.get("nb_fan"):
                score += 6 * math.log10(max(10, r["nb_fan"]))
            elif popularity == "known" and r.get("nb_fan"):
                score -= 6 * math.log10(max(10, r["nb_fan"]))
            if n not in cands or score < cands[n][0]:
                cands[n] = (score, r["rel_name"])
    out = [{"name": name, "titles": []} for _, name in sorted(cands.values())[:k]]
    if len(first) < 6:
        # Artiste inconnu des proches Deezer : l'IA nomme la scène, et on le
        # retient (proches « ai: ») pour les calculs de scène suivants
        ai = _ai_artists(t, popularity, k)
        _remember(t, ai)
        known = {norm(o["name"]) for o in out}
        out += [{"name": a["artist"], "titles": a.get("tracks") or []} for a in ai if norm(a["artist"]) not in known]
    return out[:k + 4]


def _artist_tracks(sp, name: str, titles: list, per: int) -> list:
    """Titres principaux d'un artiste via la recherche Spotify."""
    from ingest.discovery import verify_on_spotify
    got, seen, ids = [], set(), set()
    for title in titles[:2]:
        st = verify_on_spotify(sp, name, title)
        if st and norm_title(st["name"]) not in seen:
            seen.add(norm_title(st["name"]))
            got.append(st)
            ids |= {a.get("id") for a in st.get("artists") or [] if norm(a.get("name")) == norm(name)}
    if len(got) < per:
        try:
            res = sp.search_tracks(f'artist:"{name}"', limit=10)
        except SpotifyError:
            res = []
        res = [x for x in res if norm(((x.get("artists") or [{}])[0]).get("name")) == norm(name)]
        # Homonymes (5.51) : un titre vérifié désigne le bon artiste ; sans
        # titre vérifié et plusieurs artistes du même nom, on ne devine pas
        found = {((x.get("artists") or [{}])[0]).get("id") for x in res}
        if ids:
            res = [x for x in res if ((x.get("artists") or [{}])[0]).get("id") in ids]
        elif len(found) > 1:
            res = []
        res.sort(key=lambda x: -(x.get("popularity") or 0))
        for x in res:
            k = norm_title(x.get("name"))
            if k in seen or _bad_version(x.get("name"), "") or _bad_version((x.get("album") or {}).get("name"), ""):
                continue
            seen.add(k)
            got.append(x)
            if len(got) >= per:
                break
    return got[:per]


def _resolve_pending(sp, user_id, names, pool, cap) -> list:
    """Candidats de l'exploration nocturne autour de ces artistes, pas encore
    repris par la collecte : repris tout de suite."""
    from ingest.discovery import verify_on_spotify
    keys = {norm(n) for n in names}
    rows = [r for r in fetchall("""SELECT dz_id, artist, title, isrc, anchor FROM crawl_candidates
                                   WHERE user_id = ? AND status = 'new'""", (user_id,))
            if norm(r["anchor"]) in keys or norm(r["artist"]) in keys][:cap]
    if not rows:
        return []

    def check(r):
        try:
            return r, verify_on_spotify(sp, r["artist"], r["title"], r.get("isrc"))
        except Exception:
            return r, None
    with ThreadPoolExecutor(6) as ex:
        found = list(ex.map(check, rows))
    now, added, upd = now_iso(), [], []
    for r, st in found:
        if st and pool.add(st, "crawl", f"Proche de {r['anchor']}"[:80], r["anchor"], 0.66):
            added.append(st["id"])
            upd.append(("added", st["id"], now, user_id, r["dz_id"]))
        else:
            upd.append(("skip", st["id"] if st else None, now, user_id, r["dz_id"]))
    executemany("""UPDATE crawl_candidates SET status = ?, track_id = ?, resolved_at = ?
                   WHERE user_id = ? AND dz_id = ?""", upd)
    return added


def analyse(ids: list) -> int:
    """Paroles + fiche IA + scène des nouveaux titres, tout de suite."""
    if not ids:
        return 0
    ph = ",".join("?" * len(ids))
    rows = fetchall(f"""SELECT id, name, artist_ids, artist_names, album_name, release_date, duration_ms, isrc
                        FROM tracks WHERE id IN ({ph})
                        AND id NOT IN (SELECT track_id FROM track_ai)""", ids)
    for r in rows:
        r["artist_names"] = jloads(r["artist_names"], [])
        r["artist_ids"] = jloads(r["artist_ids"], [])
    if not rows:
        return 0
    classify.enrich(rows)
    n = classify.classify(rows)
    try:
        from engine.scene import map_subgenres
        subs = [(jloads(r["data"], {}) or {}).get("subgenre") for r in fetchall(
            f"SELECT data FROM track_ai WHERE track_id IN ({','.join('?' * len(rows))})", [r["id"] for r in rows])]
        map_subgenres(subs)
    except Exception as e:
        logger.warning("scene mapping failed: %s", e)
    return n


def open_artists(catalog, seed_tid: str, note: str, popularity: str = "any", k: int = 14) -> list:
    """« Le son d'abord » ou titre seul dans sa scène (5.25) : artistes qui
    répondent à la demande (« planant ») en gardant quelque chose du son du
    titre, tous genres confondus. Pas retenus comme proches : ce n'est pas
    sa scène."""
    t = catalog["tracks"].get(seed_tid) or {}
    ai = _ai_artists(t, popularity, k, note or "dans le même esprit, en sortant de sa scène")
    return [{"name": a["artist"], "titles": a.get("tracks") or []} for a in ai]


def widen(sp, user_id: str, catalog, seed_tid: str, n: int, popularity: str = "any",
          analyse_now: bool = True, job=None, artists: list = None, source: str = "scene") -> list:
    """Jusqu'à n nouveaux titres de la scène du titre (ou des artistes
    donnés) → ids ajoutés au pool (et classés si analyse_now)."""
    if n <= 0:
        return []
    artists = artists if artists is not None else scene_artists(catalog, seed_tid, popularity)
    if not artists:
        return []
    pool = _Pool(user_id)
    added = [] if source != "scene" else _resolve_pending(sp, user_id, [a["name"] for a in artists], pool, cap=n)
    per = 3 if len(artists) * 2 < n - len(added) else 2
    if len(added) < n:
        if job:
            job.update(f"Je cherche d'autres titres {'de cette scène' if source == 'scene' else 'qui collent à ta demande'} "
                       f"({len(artists)} artistes)…", force=True)
        with ThreadPoolExecutor(6) as ex:
            found = list(ex.map(lambda a: (a, _artist_tracks(sp, a["name"], a["titles"], per)), artists))
        ids = [st["id"] for _, sts in found for st in sts]
        # Écouté il y a longtemps et oublié : peut revenir, en redécouverte (5.45)
        from engine.familiar import remembered
        played = remembered(user_id, ids) if ids else set()
        seed_name = ((catalog["tracks"].get(seed_tid) or {}).get("artist_names") or ["ce titre"])[0]
        # Un titre par artiste d'abord, puis les suivants : plus d'artistes
        for rnd in range(per):
            for a, sts in found:
                if len(added) >= n:
                    break
                if rnd < len(sts) and sts[rnd]["id"] not in played and \
                        pool.add(sts[rnd], source, (f"Scène de {seed_name}" if source == "scene"
                                                    else f"Dans l'esprit de {seed_name}")[:80], seed_name, 0.68):
                    added.append(sts[rnd]["id"])
    pool.flush()
    if added and analyse_now:
        if job:
            job.update(f"Analyse de {len(added)} titres de la scène…", force=True)
        try:
            analyse(added)
        except Exception as e:
            logger.warning("scene analyse failed: %s", e)
    return added
