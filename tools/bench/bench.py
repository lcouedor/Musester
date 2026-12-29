"""Banc d'essai de la génération (5.49).

Rejoue des demandes de référence (cases.json) avec le vrai code, de bout en
bout : lecture du message par l'IA, recherche de titres sur Spotify (vraies
découvertes), composition, vérifications. Puis une IA « juge » note chaque
playlist sur les critères de l'utilisateur, dans son ordre :
  1. cohérence avec la demande (message)   2. cohérence avec la scène
  3. durée                                 4. part de découvertes
et nomme les intrus. Des « auditeurs » (personas.json) donnent leur avis
d'auditeur, en voyant les vrais titres (popularité, année, genres Spotify).

Tourne sur une COPIE de la base (branche Neon « bench », remise à zéro depuis
la production avant chaque passage) : les découvertes trouvées y sont
écrites, jamais dans la vraie base. Spotify : jeton d'application (aucune
donnée personnelle), les écritures de playlists sont simulées.

  tools/bench/run.sh            remet la copie à zéro et lance tout
  tools/bench/run.sh theme-breton mood-rain   quelques cas seulement

Résultats : tools/bench/results/<version>-<date>.json (détail, non suivi par
git) et une ligne par passage dans tools/bench/history.jsonl (suivi).
"""
import argparse
import base64
import json
import os
import sys
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
API_DIR = os.path.join(HERE, "..", "..", "api")
sys.path.insert(0, API_DIR)

PROD_ENDPOINT = "ep-hidden-forest"  # la vraie base : jamais ici


def _guard():
    url = os.getenv("DATABASE_URL") or ""
    if os.getenv("MUSESTER_BENCH") != "1" or not url or PROD_ENDPOINT in url:
        sys.exit("Banc d'essai : seulement sur la copie (MUSESTER_BENCH=1 et DATABASE_URL de la branche bench).")


_guard()

import requests  # noqa: E402

import config  # noqa: E402
from db import fetchall, fetchone  # noqa: E402
from services import llm  # noqa: E402
from services.spotify import Spotify, SpotifyError  # noqa: E402
from util import jloads  # noqa: E402

USER = os.getenv("BENCH_USER", "21swiaj55myy2enklnd6bnhsy")


# ------------------------------------------------------------ Spotify
class BenchSpotify(Spotify):
    """Jeton d'application : recherche et catalogue réels ; tout ce qui
    écrit dans un compte est simulé, ce qui lit un compte est refusé."""

    def __init__(self):
        auth = base64.b64encode(f"{config.SPOTIFY_ID}:{config.SPOTIFY_SECRET}".encode()).decode()
        r = requests.post("https://accounts.spotify.com/api/token", data={"grant_type": "client_credentials"},
                          headers={"Authorization": f"Basic {auth}"}, timeout=20)
        r.raise_for_status()
        super().__init__(r.json()["access_token"])
        self.created = {}

    def create_playlist(self, user_id, name, description):
        pid = f"bench{len(self.created) + 1}{int(time.time())}"
        self.created[pid] = {"name": name, "items": []}
        return {"id": pid}

    def update_details(self, playlist_id, name=None, description=None):
        if playlist_id in self.created and name:
            self.created[playlist_id]["name"] = name

    def replace_items(self, playlist_id, track_ids):
        self.created.setdefault(playlist_id, {"name": "?", "items": []})["items"] = list(track_ids)

    def delete_playlist(self, playlist_id):
        self.created.pop(playlist_id, None)

    def _no_account(self, *a, **k):
        raise SpotifyError(403, "bench: pas de compte")

    me = saved_tracks = saved_albums = followed_artists = top = recently_played = _no_account
    playback = user_queue = add_to_queue = play_context = _no_account


_MEM = {"peak": 0, "at": "", "step": ""}


def _rss_mb() -> float:
    try:
        import subprocess
        return int(subprocess.check_output(["ps", "-o", "rss=", "-p", str(os.getpid())]).strip()) / 1024
    except Exception:
        return 0


def _watch_memory():
    """Mémoire réelle du process, relevée 4 fois par seconde : le pic de la
    création et l'étape où il survient (ru_maxrss ne redescend jamais)."""
    import threading

    def go():
        while True:
            r = _rss_mb()
            if r > _MEM["peak"]:
                _MEM.update(peak=r, at=_MEM["step"])
            time.sleep(0.25)
    threading.Thread(target=go, daemon=True).start()


class Job:
    def __init__(self, name):
        self.name = name

    def update(self, message=None, progress=None, force=False):
        if message:
            _MEM["step"] = message
        if message and force:
            print(f"    [{self.name}] {message}", flush=True)

    def check_cancel(self):
        pass


# ------------------------------------------------------------ génération
def _seed_id(sp, seed):
    if seed.get("id"):
        return seed["id"]
    got = sp.search_tracks(seed["search"], limit=5)
    if not got:
        raise ValueError(f"introuvable sur Spotify : {seed['search']}")
    return got[0]["id"]


def run_track(sp, case):
    from daily import from_track
    tid = _seed_id(sp, case["seed"])
    from_track.ensure_track(sp, USER, tid)
    settings = from_track.clean_settings(case.get("settings") or {})
    plan, ip = from_track.build(Job(case["id"]), sp, USER, tid, settings, rnd=7)
    return [{"seed": tid, "label": plan.get("label"), "tracks": plan["tracks"], "duration_ms": plan["duration_ms"],
             "warnings": plan.get("warnings") or [], "explain": plan.get("explain") or {},
             "minutes": settings["minutes"], "discovery": settings["discovery"], "scene": settings["scene"],
             "note": settings["note"], "vocals": settings["vocals"], "popularity": settings["popularity"],
             "notes": next(iter((ip.get("notes") or {}).values()), {}) or {}}]


def run_day(sp, case):
    from daily import generate
    generate.Spotify = lambda token: sp
    generate.get_valid_token = lambda uid: "bench"
    sounds = [{"id": _seed_id(sp, s), "label": s.get("label") or ""} for s in case["seeds"]]
    answers = {"sounds": sounds, **(case.get("answers") or {})}
    day = "2099-01-%02d" % (1 + hash(case["id"]) % 28)
    generate.run(Job(case["id"]), USER, day, "guided", answers)
    out = []
    for r in fetchall("""SELECT spotify_id, name, track_ids, duration_ms, explain FROM managed_playlists
                         WHERE user_id = ? AND day = ? AND status = 'active'""", (USER, day)):
        ex = jloads(r["explain"], {}) or {}
        fr = ex.get("from") or {}
        out.append({"seed": fr.get("id"), "label": r["name"], "tracks": jloads(r["track_ids"], []),
                    "duration_ms": r["duration_ms"], "warnings": ex.get("warnings") or [],
                    "explain": ex.get("explain") or {}, "minutes": None,
                    "discovery": answers.get("discovery"), "scene": "near",
                    "note": fr.get("note") or "", "day_text": answers.get("free_text") or ""})
    # Texte du matin restreint par l'IA à certaines playlists : il a rejoint leur
    # note et ne vaut pas pour les autres.
    text = (answers.get("free_text") or "").strip()
    if text and any(text in o["note"] for o in out):
        for o in out:
            o["day_text"] = ""
    return out


# ------------------------------------------------------------ jugement
def _describe(ids):
    rows = {}
    for i in range(0, len(ids), 200):
        chunk = ids[i:i + 200]
        for r in fetchall(f"""SELECT t.id, t.name, t.artist_names, t.release_date, t.popularity, a.data AS ai
                              FROM tracks t LEFT JOIN track_ai a ON a.track_id = t.id
                              WHERE t.id IN ({','.join('?' * len(chunk))})""", chunk):
            rows[r["id"]] = r
    lines = []
    for n, tid in enumerate(ids):
        r = rows.get(tid)
        if not r:
            lines.append(f"{n}. ?")
            continue
        f = jloads(r["ai"], {}) or {}
        lines.append(f"{n}. {', '.join(jloads(r['artist_names'], [])[:2])} — {r['name']} "
                     f"({(r['release_date'] or '?')[:4]}, {f.get('subgenre') or f.get('family') or '?'}, "
                     f"humeurs : {', '.join(f.get('moods') or []) or '?'}, voix : {f.get('vocals') or '?'}, "
                     f"popularité {r['popularity'] if r['popularity'] is not None else '?'})")
    return "\n".join(lines)


_JUDGE = """Tu évalues une playlist générée par une application de playlists musicales, pour un utilisateur exigeant. Ses critères, par ordre d'importance :
1. prompt : cohérence avec ce qu'il a écrit (message). S'il n'a rien écrit, note la cohérence avec le titre de départ.
2. scene : cohérence avec le style / la scène du titre de départ, selon le réglage (« sa scène » = la scène de l'artiste ; « et ses voisines » = un peu plus large ; « le son d'abord » / « tous styles » = le style peut changer si la demande le veut).
3. La durée et la part de découvertes sont mesurées à part : ne les note pas.

Sois sévère et concret : un titre qui n'a rien à faire là est un intrus, même s'il est bon. Donne les numéros des intrus avec une raison courte. Notes de 0 à 10 (10 = un humain passionné n'aurait rien à redire)."""

_JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "prompt": {"type": "integer"}, "scene": {"type": "integer"},
        "intruders": {"type": "array", "items": {"type": "object", "properties": {
            "n": {"type": "integer"}, "why": {"type": "string"}}, "required": ["n", "why"], "additionalProperties": False}},
        "comment": {"type": "string"},
    },
    "required": ["prompt", "scene", "intruders", "comment"], "additionalProperties": False,
}

_PERSONA_SCHEMA = {
    "type": "object",
    "properties": {"score": {"type": "integer"}, "keep": {"type": "boolean"}, "feedback": {"type": "string"},
                   "wanted": {"type": "array", "items": {"type": "object", "properties": {
                       "artist": {"type": "string"}, "title": {"type": "string"}},
                       "required": ["artist", "title"], "additionalProperties": False}}},
    "required": ["score", "keep", "feedback", "wanted"], "additionalProperties": False,
}


def wanted_on_spotify(sp, wanted):
    """Les titres qu'un auditeur aurait voulu entendre, cherchés sur Spotify :
    existent-ils, et sont-ils déjà dans ta bibliothèque ou dans le pool de
    l'app ? (ce que l'app rate, ou ne pouvait pas trouver)."""
    from ingest.discovery import verify_on_spotify
    out = []
    for w in (wanted or [])[:3]:
        st = verify_on_spotify(sp, w["artist"], w["title"])
        if not st:
            out.append({**w, "spotify": False})
            continue
        liked = fetchone("SELECT 1 AS x FROM library WHERE user_id = ? AND track_id = ? AND removed_at IS NULL",
                         (USER, st["id"]))
        known = fetchone("SELECT 1 AS x FROM tracks WHERE id = ?", (st["id"],))
        out.append({**w, "spotify": True, "id": st["id"], "liked": bool(liked), "in_base": bool(known)})
    return out

SCENE_FR = {"strict": "sa scène", "near": "sa scène et ses voisines", "open": "le son d'abord", "any": "tous styles"}


def judge(case, pl, personas, sp=None):
    seed = fetchone("SELECT name, artist_names FROM tracks WHERE id = ?", (pl["seed"],)) or {}
    asked = " ; ".join(x for x in (pl.get("note"), pl.get("day_text")) if x) or "(rien d'écrit)"
    head = (f"Titre de départ : {', '.join(jloads(seed.get('artist_names'), []) or ['?'])} — {seed.get('name')}\n"
            f"Message écrit : {asked}\n"
            + ("(Le texte du matin valait pour la journée ; l'application devait décider à quelle(s) playlist(s) "
               "il se rapporte : ce message est celui retenu pour cette playlist.)\n" if pl.get("day_text") else "")
            + f"Réglage de scène : {SCENE_FR.get(pl.get('scene'), pl.get('scene'))}\n"
            + (f"Voix : {pl['vocals']}\n" if pl.get("vocals") not in (None, "any") else "")
            + (f"Notoriété : {pl['popularity']}\n" if pl.get("popularity") not in (None, "any") else "")
            + f"Ce qu'un humain attend : {case.get('expect')}\n\n"
            f"Playlist « {pl.get('label')} » :\n{_describe(pl['tracks'])}")
    j = llm.structured(config.MODEL_DISCOVERY, _JUDGE, head, _JUDGE_SCHEMA, name="bench_judge", effort="low")
    views = []
    for p in personas:
        try:
            v = llm.structured(config.MODEL_LIGHT, f"Tu es {p['who']} Tu écoutes une playlist qu'une application t'a "
                               "faite. Réagis en auditeur honnête : note de 0 à 10, garderais-tu cette playlist, "
                               "en deux phrases ce qui va et ce qui cloche, et jusqu'à 3 titres précis (artiste, "
                               "titre exact) que tu aurais voulu y entendre.", head, _PERSONA_SCHEMA,
                               name="bench_persona")
            v["wanted"] = wanted_on_spotify(sp, v.get("wanted"))
            views.append({"persona": p["id"], **v})
        except Exception as e:
            views.append({"persona": p["id"], "error": str(e)[:100]})
    return j, views


def measures(pl):
    ex = pl.get("explain") or {}
    cats = [(ex.get(t) or {}).get("cat") for t in pl["tracks"]]
    unknown = sum(1 for c in cats if c in ("deep_cut", "new_artist"))
    m = {"tracks": len(pl["tracks"]), "minutes": round((pl["duration_ms"] or 0) / 60000),
         "discoveries": round(unknown / max(1, len(cats)), 2)}
    if pl.get("minutes"):
        m["duration_ratio"] = round(m["minutes"] / pl["minutes"], 2)
    return m


def _spent(before):
    """Jetons et dollars dépensés par l'application depuis `before` (le juge n'est pas compté)."""
    out = {"calls": 0, "usd": 0.0, "by": {}}
    for (name, model), v in llm.by_name.items():
        b = before.get((name, model)) or {"calls": 0, "input": 0, "cached": 0, "output": 0}
        d = {k: v[k] - b[k] for k in v}
        if not d["calls"]:
            continue
        usd = llm.cost(model, d["input"], d["cached"], d["output"])
        out["calls"] += d["calls"]
        out["usd"] += usd
        out["by"][f"{name}/{model}"] = {**d, "usd": round(usd, 5)}
    out["usd"] = round(out["usd"], 5)
    return out


# ------------------------------------------------------------ passage
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("only", nargs="*")
    ap.add_argument("--no-personas", action="store_true")
    args = ap.parse_args()
    cases = json.load(open(os.path.join(HERE, "cases.json")))["cases"]
    if args.only:
        cases = [c for c in cases if c["id"] in args.only]
    personas = [] if args.no_personas else json.load(open(os.path.join(HERE, "personas.json")))["personas"]
    from app import VERSION
    sp = BenchSpotify()
    # Tes playlists d'aujourd'hui (copiées de la vraie base) ne comptent pas :
    # sinon l'app évite leurs titres (pas deux fois le même titre par jour)
    from datetime import date
    from db import execute
    today = date.today().isoformat()
    execute("""UPDATE managed_playlists SET day = '2000-01-01', created_at = '2000-01-01T00:00:00Z'
               WHERE user_id = ? AND (day >= ? OR created_at >= ?)""", (USER, today, today))
    results = []
    _watch_memory()
    for case in cases:
        print(f"== {case['id']}", flush=True)
        _MEM.update(peak=_rss_mb(), at="")
        t0 = time.time()
        before = {k: dict(v) for k, v in llm.by_name.items()}
        try:
            pls = run_track(sp, case) if case["kind"] == "track" else run_day(sp, case)
        except Exception as e:
            print(f"   ÉCHEC : {e}", flush=True)
            results.append({"case": case["id"], "error": str(e)[:300]})
            continue
        spent = _spent(before)
        import resource
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1e6 if sys.platform == "darwin" else 1e3)
        print(f"   mémoire : pic de la création {_MEM['peak']:.0f} Mo (pendant « {_MEM['at']} »), "
              f"pic du process {rss:.0f} Mo", flush=True)
        print(f"   coût IA de la création : {spent['usd']:.4f} $ ({spent['calls']} appels)", flush=True)
        for pl in pls:
            j, views = judge(case, pl, personas, sp)
            m = measures(pl)
            names = _describe(pl["tracks"]).split("\n")
            res = {"case": case["id"], "label": pl.get("label"), "seed": pl["seed"], **m, "list": names,
                   "prompt": j["prompt"], "scene": j["scene"], "intruders": [
                       {"track": names[i["n"]] if 0 <= i["n"] < len(names) else i["n"], "why": i["why"]}
                       for i in j["intruders"]],
                   "comment": j["comment"], "warnings": pl.get("warnings"), "personas": views,
                   "llm": spent if pl is pls[0] else None,
                   "seconds": round(time.time() - t0)}
            results.append(res)
            print(f"   {pl.get('label')} : demande {j['prompt']}/10, scène {j['scene']}/10, "
                  f"{m['minutes']} min ({m.get('duration_ratio', '-')}), découvertes {m['discoveries']:.0%}, "
                  f"{len(j['intruders'])} intrus", flush=True)
            nts = pl.get("notes") or {}
            for i in j["intruders"][:6]:
                tid = pl["tracks"][i["n"]] if 0 <= i["n"] < len(pl["tracks"]) else None
                sc = "".join(f" {k[0]}={(nts.get(k) or {}).get(tid, '-')}" for k in ("theme_scores", "ask_scores")
                             if nts.get(k)) if tid else ""
                print(f"      ✗ {names[i['n']] if 0 <= i['n'] < len(names) else i['n']} — {i['why']}"
                      f"{' [IA' + sc + ']' if sc else ''}", flush=True)
            for v in views:
                if "score" in v:
                    print(f"      {v['persona']} : {v['score']}/10 {'garde' if v['keep'] else 'jette'} — {v['feedback']}",
                          flush=True)
                    for w in v.get("wanted") or []:
                        where = ("introuvable sur Spotify" if not w["spotify"] else "dans tes likes" if w["liked"]
                                 else "déjà en base" if w["in_base"] else "nouveau pour l'app")
                        print(f"         + {w['artist']} — {w['title']} ({where})", flush=True)

    ok = [r for r in results if "prompt" in r]
    summary = {"version": VERSION, "at": datetime.now(timezone.utc).isoformat()[:19], "cases": len(cases),
               "failed": len(results) - len(ok),
               "prompt": round(sum(r["prompt"] for r in ok) / max(1, len(ok)), 2),
               "scene": round(sum(r["scene"] for r in ok) / max(1, len(ok)), 2),
               "duration": round(sum(min(1.0, r.get("duration_ratio", 1.0)) for r in ok) / max(1, len(ok)), 2),
               "intruders": sum(len(r["intruders"]) for r in ok),
               "llm_usd": round(sum((r.get("llm") or {}).get("usd", 0) for r in ok), 4),
               "only": args.only or None}
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    with open(os.path.join(HERE, "results", f"{VERSION}-{summary['at'].replace(':', '')}.json"), "w") as f:
        json.dump({"summary": summary, "results": results}, f, ensure_ascii=False, indent=1)
    with open(os.path.join(HERE, "history.jsonl"), "a") as f:
        f.write(json.dumps(summary, ensure_ascii=False) + "\n")
    print("\nRÉSUMÉ", json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
