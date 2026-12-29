"""Test d'intégration génération → Spotify (simulé) → régénération → rétention,
sur une base SQLite temporaire."""
import os
import random

os.environ.setdefault("MUSESTER_TESTING", "1")

import pytest

import db
from util import jdumps, jloads


class FakeJob:
    def update(self, *a, **k):
        pass

    def check_cancel(self):
        pass


class FakeSpotify:
    playlists = {}
    deleted = []
    created = 0

    def __init__(self, token=None):
        pass

    def create_playlist(self, user_id, name, desc):
        FakeSpotify.created += 1
        pid = f"pl{FakeSpotify.created}"
        FakeSpotify.playlists[pid] = {"name": name, "items": []}
        return {"id": pid}

    def update_details(self, pid, name=None, description=None):
        from services.spotify import SpotifyError
        if pid not in FakeSpotify.playlists:
            raise SpotifyError(404, "not found")
        FakeSpotify.playlists[pid]["name"] = name

    def replace_items(self, pid, ids):
        FakeSpotify.playlists[pid]["items"] = list(ids)

    def delete_playlist(self, pid):
        FakeSpotify.deleted.append(pid)
        FakeSpotify.playlists.pop(pid, None)

    def _pages(self, path, params, key=None):
        from services.spotify import SpotifyError
        pid = path.split("/")[2]
        if pid not in FakeSpotify.playlists:
            raise SpotifyError(404, "not found")
        for t in FakeSpotify.playlists[pid]["items"]:
            yield {"item": {"id": t, "type": "track"}}

    def tracks(self, ids):
        return []


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "SQLITE_PATH", str(tmp_path / "t.db"))
    if db.DATABASE_URL:  # exécution contre un Postgres de test jetable
        # Garde-fou : jamais sur une base qui n'est pas explicitement de test
        # (un DATABASE_URL de prod resté dans le shell l'a effacée le 05/12/2026)
        if os.getenv("MUSESTER_TEST_PG") != "1":
            pytest.exit("DATABASE_URL défini : tests refusés (MUSESTER_TEST_PG=1 pour un Postgres jetable)", 2)
        with db.db_conn() as c:
            c.execute("DROP SCHEMA public CASCADE")
            c.execute("CREATE SCHEMA public")
    from schema import init_schema
    init_schema()
    from daily import generate as gen
    monkeypatch.setattr(gen, "Spotify", FakeSpotify)
    monkeypatch.setattr(gen, "get_valid_token", lambda uid: "tok")
    FakeSpotify.playlists, FakeSpotify.deleted, FakeSpotify.created = {}, [], 0
    _seed()
    return gen


KINDS = {
    "score": ("film score", 2, 1, "slow", "instrumental", 0, dict(focus=3, chill=3, drive=1, workout=0, social=1, party=0, commute=2, morning=1)),
    "rock": ("rock", 4, 3, "fast", "vocal", 1, dict(focus=0, chill=0, drive=3, workout=3, social=1, party=2, commute=3, morning=2)),
    "pop": ("pop", 3, 1, "mid", "vocal", 1, dict(focus=0, chill=1, drive=3, workout=2, social=3, party=3, commute=3, morning=3)),
}


def _seed():
    rng = random.Random(0)
    tracks, lib, ai = [], [], []
    for kind, (fam, e, h, tempo, vox, lyr, ctx) in KINDS.items():
        for i in range(60):
            tid = f"{kind}{i}"
            tracks.append((tid, tid, jdumps([f"{kind}_a{i % 12}"]), jdumps([f"{kind} artist {i % 12}"]),
                           f"alb_{kind}", "Album", 205000))
            lib.append(("u1", tid, f"2026-{rng.randint(1, 11):02d}-{rng.randint(1, 28):02d}T10:00:00Z"))
            ai.append((tid, jdumps({"family": fam, "family2": "none", "energy": e, "valence": 3, "heaviness": h,
                                    "tempo": tempo, "vocals": vox, "lyrics_focus": lyr, "danceability": 3,
                                    "texture": "mixed", "moods": [], "contexts": ctx, "known": True,
                                    "confidence": "high", "subgenre": fam}), "test", 1, "2026-12-01T00:00:00Z"))
    db.executemany("INSERT INTO tracks (id, name, artist_ids, artist_names, album_id, album_name, duration_ms) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?)", tracks)
    db.executemany("INSERT INTO library (user_id, track_id, added_at) VALUES (?, ?, ?)", lib)
    db.executemany("INSERT INTO track_ai (track_id, data, model, version, classified_at) VALUES (?, ?, ?, ?, ?)", ai)


def S(*ids, **kw):
    """Réponses du matin : des titres de départ (genres différents = une
    playlist chacun)."""
    return {"sounds": [{"id": i, "label": i} for i in ids], **kw}


def test_generate_regenerate_and_retention(env):
    gen = env
    s = gen.run(FakeJob(), "u1", "2026-12-01", "guided", S("score1", "rock1", discovery="balanced"))
    assert len(s["playlists"]) == 2 and not s["errors"]
    assert FakeSpotify.created == 2
    names = sorted(p["name"] for p in FakeSpotify.playlists.values())
    assert not any("2026" in n for n in names)

    # Régénération d'une seule playlist : même playlist Spotify, contenu remplacé
    focus_id = next(p["spotify_id"] for p in s["playlists"] if p["context"] == "sound1")
    before = list(FakeSpotify.playlists[focus_id]["items"])
    s2 = gen.run(FakeJob(), "u1", "2026-12-01", "guided", None, "sound1")
    assert FakeSpotify.created == 2
    assert s2["playlists"][0]["spotify_id"] == focus_id
    assert FakeSpotify.playlists[focus_id]["items"] != before
    row = db.fetchone("SELECT regen_count FROM managed_playlists WHERE spotify_id = ?", (focus_id,))
    assert row["regen_count"] == 1

    # Régénération complète avec d'autres réponses : la première garde sa
    # place, la nouvelle reprend l'emplacement de l'autre (rien de créé ni supprimé)
    s3 = gen.run(FakeJob(), "u1", "2026-12-01", "guided", S("score1", "pop1", discovery="explore"))
    assert FakeSpotify.created == 2 and not FakeSpotify.deleted
    assert any(p["spotify_id"] == focus_id for p in s3["playlists"])

    # Jours suivants : mêmes emplacements, jamais de suppression
    for day in ("2026-12-02", "2026-12-03", "2026-12-04"):
        s4 = gen.run(FakeJob(), "u1", day, "guided", S("score1", discovery="balanced"))
        assert s4["playlists"][0]["spotify_id"] == focus_id  # toujours au même endroit
    assert FakeSpotify.created == 2 and not FakeSpotify.deleted
    free = [p for p in FakeSpotify.playlists.values() if p["name"] == "Musester · libre"]
    assert len(free) == 1 and free[0]["items"] == []  # l'emplacement inutile est vidé, pas supprimé
    # Une playlist de plus reprend l'emplacement libre
    s5 = gen.run(FakeJob(), "u1", "2026-12-05", "guided", S("score1", "pop2", discovery="balanced"))
    assert FakeSpotify.created == 2 and len(s5["playlists"]) == 2

    # Propositions enregistrées
    days = db.fetchone("SELECT COUNT(DISTINCT day) AS n FROM proposals WHERE user_id = 'u1' AND playlist_id = ?",
                       (focus_id,))["n"]
    assert days == 5  # l'historique de chaque jour est conservé malgré la réutilisation


def test_old_daily_playlists_beyond_slots_are_cleaned_once(env):
    gen = env
    for i in range(8):  # héritage d'avant les emplacements : une playlist par jour
        db.execute("""INSERT INTO managed_playlists (spotify_id, user_id, day, context, name, status, regen_count,
                      created_at, updated_at) VALUES (?, 'u1', ?, 'focus', ?, 'active', 0, ?, ?)""",
                   (f"old{i}", f"2026-11-{10 + i:02d}", f"Travail — {i}", f"2026-11-{10 + i:02d}T08:00:00Z",
                    f"2026-11-{10 + i:02d}T08:00:00Z"))
        FakeSpotify.playlists[f"old{i}"] = {"name": f"Travail — {i}", "items": ["x"]}
    s = gen.run(FakeJob(), "u1", "2026-12-01", "guided", S("score1", "rock1", discovery="balanced"))
    assert FakeSpotify.created == 0  # les anciennes playlists servent d'emplacements
    assert len(s["expired"]) == 3 and len(FakeSpotify.deleted) == 3
    live = db.fetchall("SELECT status FROM managed_playlists WHERE status IN ('active', 'free')")
    assert len(live) == 5


def test_playlist_deleted_by_user_is_recreated(env):
    gen = env
    s = gen.run(FakeJob(), "u1", "2026-12-01", "guided", S("score1", discovery="balanced"))
    pid = s["playlists"][0]["spotify_id"]
    FakeSpotify.playlists.pop(pid)  # supprimée à la main dans Spotify
    s2 = gen.run(FakeJob(), "u1", "2026-12-01", "again")
    assert s2["playlists"][0]["spotify_id"] != pid
    assert db.fetchone("SELECT status FROM managed_playlists WHERE spotify_id = ?", (pid,))["status"] == "gone"


def test_auto_mode_uses_habits(env):
    gen = env
    gen.run(FakeJob(), "u1", "2026-11-25", "guided", S("score1", "rock1", discovery="balanced"))
    # 5.15 : « Fais-moi confiance » part des titres proposés le matin
    s = gen.run(FakeJob(), "u1", "2026-12-02", "auto")
    assert 1 <= len(s["playlists"]) <= 2 and all(p["context"].startswith("sound") for p in s["playlists"])


def test_rules_violations_are_replaced(env, monkeypatch):
    gen = env
    from daily import rules as rules_mod
    rules_mod.add("u1", "pas de cet artiste")
    flagged = {}

    def fake_verify(plans, rules, tracks):
        out = []
        for p in plans:
            # Un autre artiste que celui du titre de départ (jamais retiré)
            first = tracks[p["tracks"][0]]["artist_names"][0]
            target = next(tracks[t]["artist_names"][0] for t in p["tracks"] if tracks[t]["artist_names"][0] != first)
            for tid in p["tracks"]:
                if target in tracks[tid]["artist_names"]:
                    out.append({"context": p["context"], "track_id": tid, "rule_id": rules[0]["id"], "why": "artiste exclu"})
                    flagged[tid] = True
        return out
    monkeypatch.setattr(gen.rules_mod, "verify", fake_verify)
    s = gen.run(FakeJob(), "u1", "2026-12-01", "guided", S("rock1", discovery="comfort"))
    pl = next(iter(FakeSpotify.playlists.values()))
    assert flagged and not set(flagged) & set(pl["items"])
    row = db.fetchone("SELECT explain FROM managed_playlists")
    assert jloads(row["explain"])["rules"]["removed"]


def test_rules_disabled_are_ignored(env, monkeypatch):
    gen = env
    from daily import rules as rules_mod
    rules_mod.save("u1", {"enabled": False, "items": [{"id": "r1", "text": "x", "on": True, "kind": "exclude",
                                                         "families": ["rock"], "contexts": []}]})
    called = []
    monkeypatch.setattr(gen.rules_mod, "verify", lambda *a: called.append(1) or [])
    gen.run(FakeJob(), "u1", "2026-12-01", "guided", S("rock1", discovery="comfort"))
    assert not called


@pytest.fixture()
def client(env, monkeypatch):
    import routes
    monkeypatch.setattr(routes, "_user", lambda: "u1")
    monkeypatch.setattr(routes, "get_valid_token", lambda uid: "tok")
    from app import app
    return app.test_client()


def test_cron_collect_requires_token(client, monkeypatch):
    import config
    from ingest import prep
    monkeypatch.setattr(config, "CRON_TOKEN", "s3cret")
    monkeypatch.setattr(prep, "collect_all", lambda: {"ok": True})
    assert client.post("/api/cron/collect").status_code == 403
    assert client.post("/api/cron/collect", headers={"X-Cron-Token": "nope"}).status_code == 403
    r = client.post("/api/cron/collect", headers={"X-Cron-Token": "s3cret"})
    assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store"


def test_contexts_batch_and_track_sheet_fresh(client):
    r = client.put("/api/track/score1/contexts", json={"values": {"workout": 3, "focus": 0}})
    assert r.status_code == 200
    t = client.get("/api/track/score1").get_json()["data"]
    lv = {c["id"]: c for c in t["contexts"]}
    assert lv["workout"]["human"] and lv["workout"]["level"] != "no"
    assert lv["focus"]["level"] == "no" and t["reviewed"]
    # Le cache du catalogue ne masque pas une correction faite ensuite
    client.put("/api/track/score1/contexts", json={"values": {"workout": None, "focus": None}})
    t = client.get("/api/track/score1").get_json()["data"]
    lv = {c["id"]: c for c in t["contexts"]}
    assert not lv["workout"]["human"] and lv["focus"]["level"] != "no"
    assert client.put("/api/track/score1/contexts", json={"values": {"nope": 1}}).status_code == 400


def test_read_retry_on_dropped_connection():
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise db.RETRYABLE[0]("server closed the connection unexpectedly")
        return "ok"
    assert db._read(flaky) == "ok" and len(calls) == 2


def test_remove_from_playlist_replaces_and_learns(env, monkeypatch):
    gen = env
    from daily import edit
    s = gen.run(FakeJob(), "u1", "2026-12-01", "guided", S("score1", "rock1", discovery="comfort"))
    sid = next(p["spotify_id"] for p in s["playlists"] if p["context"] == "sound2")
    items = list(FakeSpotify.playlists[sid]["items"])
    n = len(items)
    fs = FakeSpotify()
    # Pas ici : remplacé à la même place, sans rien changer à la fiche du
    # titre (une playlist autour d'un son n'est pas un moment)
    r = edit.remove_from_playlist("u1", sid, items[0], "here_excluded", sp=fs)
    new = FakeSpotify.playlists[sid]["items"]
    assert r["replacement"] and new[0] == r["replacement"] and items[0] not in new and len(new) == n
    assert not db.fetchone("SELECT 1 AS x FROM feature_overrides WHERE track_id = ?", (items[0],))
    # Plus jamais : statut « Pas pour moi »
    edit.remove_from_playlist("u1", sid, items[1], "never", sp=fs)
    assert db.fetchone("SELECT status FROM priorities WHERE item_id = ?", (items[1],))["status"] == "avoid"
    # Pas aujourd'hui : rien d'appris, mais pas de retour le même jour, même en régénérant
    edit.remove_from_playlist("u1", sid, items[2], "today", sp=fs)
    assert not db.fetchone("SELECT 1 AS x FROM feature_overrides WHERE track_id = ?", (items[2],))
    gen.run(FakeJob(), "u1", "2026-12-01", "again")
    for p in FakeSpotify.playlists.values():
        assert not {items[1], items[2]} & set(p["items"]) or p is None
    # « Pas ici » = pas dans CETTE playlist, même refaite (ailleurs, il reste possible)
    row = db.fetchone("SELECT track_ids, explain FROM managed_playlists WHERE context = 'sound2' AND status = 'active'")
    assert items[0] not in jloads(row["track_ids"]) and items[0] in jloads(row["explain"])["removed"]
    ex = jloads(db.fetchone("SELECT explain FROM managed_playlists WHERE spotify_id = ?", (sid,))["explain"])
    assert ex["families"] and ex["families"][0][1] > 0


def test_propagate_correction_to_album(client):
    sib = client.get("/api/track/score1/siblings?scope=album").get_json()["data"]
    ids = [x["id"] for x in sib[:5]]
    assert ids and "score1" not in ids
    r = client.post("/api/track/score1/propagate", json={"feature": "ctx:workout", "value": 2,
                                                         "track_ids": ids + ["rock1"]})
    assert r.get_json()["data"]["applied"] == 5  # rock1 n'est pas du même album : ignoré
    n = db.fetchone("SELECT COUNT(*) AS n FROM feature_overrides WHERE feature = 'ctx:workout'")["n"]
    assert n == 5


def test_discovery_rests_only_when_listening_went_past_it(env):
    from ingest import discovery
    for x in ("x59", "x58"):
        db.execute("INSERT INTO discovery (user_id, track_id, source, status, added_at) VALUES ('u1', ?, 'x', 'active', '2026-11-01T00:00:00Z')", (x,))
    for k, day in enumerate(("2026-11-20", "2026-11-21", "2026-11-22")):
        at = f"{day}T07:00:00Z"
        rows = [("u1", "S1", f"rock{i}", day, at, "familiar", i) for i in range(10)]
        rows += [("u1", "S1", "x59", day, at, "new_artist", 3), ("u1", "S1", "x58", day, at, "new_artist", 9)]
        db.executemany("INSERT INTO proposals (user_id, playlist_id, track_id, day, proposed_at, category, position) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        # Écoute jusqu'au titre en position 6 : x59 (3) a été dépassé, x58 (9) jamais atteint
        db.executemany("INSERT INTO plays (user_id, played_at, track_id, context_uri) VALUES (?, ?, ?, ?)",
                       [("u1", f"{day}T08:0{i}:00Z", f"rock{i}", "spotify:playlist:S1") for i in (0, 1, 6)])
    discovery._hygiene("u1", None)
    st = {r["track_id"]: r["status"] for r in db.fetchall("SELECT track_id, status FROM discovery")}
    assert st["x59"] == "resting" and st["x58"] == "active"


def test_history_reports_how_far_playlists_were_heard(client, env):
    gen = env
    s = gen.run(FakeJob(), "u1", "2026-12-01", "guided", S("score1", discovery="comfort"))
    sid = s["playlists"][0]["spotify_id"]
    items = FakeSpotify.playlists[sid]["items"]
    db.executemany("INSERT INTO plays (user_id, played_at, track_id, context_uri) VALUES (?, ?, ?, ?)",
                   [("u1", f"2099-01-01T08:0{i}:00Z", items[i], f"spotify:playlist:{sid}") for i in (0, 1, 4)])
    h = client.get("/api/history").get_json()["data"]
    pl = h["generations"][0]["summary"]["playlists"][0]
    assert pl["listen"] == {"heard": 3, "reached": 5}


def test_import_extended_history_dedupes_api_plays(client):
    import io, json, zipfile
    # Une écoute déjà collectée par l'API (même titre, horodatage dans la fenêtre de l'écoute exportée)
    db.execute("INSERT INTO plays (user_id, played_at, track_id, context_uri) VALUES ('u1', '2026-11-10T08:03:10Z', 'rock1', NULL)")
    export = [
        {"ts": "2026-11-10T08:03:20Z", "ms_played": 200000, "spotify_track_uri": "spotify:track:rock1",
         "reason_start": "trackdone", "reason_end": "trackdone", "shuffle": False, "skipped": False, "platform": "ios"},
        {"ts": "2026-11-10T08:04:00Z", "ms_played": 12000, "spotify_track_uri": "spotify:track:rock2",
         "reason_start": "trackdone", "reason_end": "fwdbtn", "shuffle": False, "skipped": True, "platform": "ios"},
        # Écoute hors ligne synchronisée à la même seconde qu'une autre : gardée aussi
        {"ts": "2026-11-10T08:04:00Z", "ms_played": 150000, "spotify_track_uri": "spotify:track:rock3",
         "reason_start": "trackdone", "reason_end": "trackdone", "shuffle": False, "skipped": False, "platform": "ios"},
        {"ts": "2025-06-01T20:00:00Z", "ms_played": 180000, "spotify_track_uri": "spotify:track:score1",
         "reason_start": "clickrow", "reason_end": "endplay", "shuffle": True, "skipped": None, "platform": "osx"},
        {"ts": "2025-06-01T21:00:00Z", "ms_played": 900000, "spotify_episode_uri": "spotify:episode:pod"},
    ]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Spotify Extended Streaming History/Streaming_History_Audio_2025-2026.json", json.dumps(export))
        z.writestr("Spotify Extended Streaming History/Streaming_History_Video_2025.json", "[]")
    from ingest import history_import
    r = history_import.run(FakeJob(), "u1", [("my_spotify_data.zip", buf.getvalue())])
    assert r == {"read": 4, "added": 3, "merged": 1, "tracks_fetched": 0, "from": "2025-06-01", "to": "2026-11-10"}
    rows = {x["track_id"]: x for x in db.fetchall("SELECT * FROM plays WHERE user_id = 'u1'")}
    assert rows["rock1"]["ms_played"] == 200000 and rows["rock1"]["platform"] == "ios"  # complétée, pas dupliquée
    assert rows["rock2"]["reason_end"] == "fwdbtn" and rows["rock2"]["source"] == "export"
    assert rows["rock3"]["played_at"] == "2026-11-10T08:04:00.001Z"
    # Réimporter ne duplique rien
    r2 = history_import.run(FakeJob(), "u1", [("my_spotify_data.zip", buf.getvalue())])
    assert db.fetchone("SELECT COUNT(*) AS n FROM plays WHERE user_id = 'u1'")["n"] == 4
    # Route HTTP (multipart)
    resp = client.post("/api/import/history", data={"files": (io.BytesIO(buf.getvalue()), "x.zip")},
                       content_type="multipart/form-data")
    assert resp.status_code == 200 and resp.get_json()["data"]["job_id"]


def test_heard_tracks_from_imported_history_are_fetched_once(client):
    from datetime import datetime, timedelta, timezone
    from ingest.library import fetch_heard_tracks
    now = datetime.now(timezone.utc)
    rows = []
    for k, (tid, n) in enumerate((("old1", 4), ("gone1", 3), ("once1", 2))):
        for i in range(n):
            at = (now - timedelta(days=10 + k, hours=i)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            rows.append(("u1", at, tid, 200000, "export"))
    db.executemany("INSERT INTO plays (user_id, played_at, track_id, ms_played, source) VALUES (?, ?, ?, ?, ?)", rows)
    asked = []

    class Sp:
        def tracks(self, ids):
            asked.append(list(ids))
            # old1 servi sous une autre édition ; gone1 introuvable
            return [{"id": "old1b", "name": "Vieux titre", "artists": [{"id": "a9", "name": "Artiste"}],
                     "album": {"id": "al9", "name": "Album"}, "duration_ms": 200000,
                     "linked_from": {"id": "old1"}}]
    assert fetch_heard_tracks(Sp(), "u1") == 1
    assert asked == [["old1", "gone1"]]  # écoutés ≥ 3 fois seulement, le plus écouté d'abord
    assert db.fetchone("SELECT name FROM tracks WHERE id = 'old1'")["name"] == "Vieux titre"
    # Rien n'est redemandé, pas même le titre introuvable
    assert fetch_heard_tracks(Sp(), "u1") == 0 and len(asked) == 1


def test_new_answers_shape_the_day(env):
    gen = env
    from engine.params import merged
    p = merged()
    intent = gen.build_intent(S("rock1", "score1", discovery="comfort", energy="high", time="long",
                                avoid=["pop", "nope"]), p)
    assert intent["energy_shift"] == 1 and intent["avoid_families"] == ["pop"]
    assert intent["durations"]["sound1"] > p["durations"]["sound1"] and intent["discovery"] == 0.1
    s = gen.run(FakeJob(), "u1", "2026-12-01", "guided", S("rock1", discovery="balanced", avoid=["pop"]))
    items = FakeSpotify.playlists[s["playlists"][0]["spotify_id"]]["items"]
    assert items and not any(t.startswith("pop") for t in items)


def test_questions_ask_more_with_prefilled_defaults(client):
    q = client.get("/api/today?day=2026-12-01&hour=9").get_json()["data"]
    dims = [x["dimension"] for x in q["questions"]]
    assert dims[0] == "sounds"
    for d in ("time", "discovery", "avoid"):
        assert d in dims
    # Plus de question d'énergie (5.58)
    assert "vibe" not in dims and "contexts" not in dims and "energy" not in dims
    # Des durées, pas des fourchettes (5.58)
    tq = next(x for x in q["questions"] if x["dimension"] == "time")
    assert [o["label"] for o in tq["options"]] == ["45 min", "1 h 30", "2 h", "3 h", "4 h"]
    # Sans attendre les titres proposés, chargés à part (5.58)
    lite = client.get("/api/today?day=2026-12-01&hour=9&lite=1").get_json()["data"]
    assert lite["suggestions"] is None and lite["questions"]
    only = client.get("/api/today?day=2026-12-01&only=suggestions").get_json()["data"]
    assert len(only) >= 3
    sug = q["suggestions"]
    assert len(sug) >= 3 and len({x["id"] for x in sug}) == len(sug)
    # Des sons différents : pas trois titres du même genre en tête
    assert len({x["genre"] for x in sug[:3]}) >= 2
    assert q["defaults"]["time"] == "medium"
    assert {f["value"] for f in q["families"]} >= {"rock", "pop", "film score"}


def test_collect_recent_activity(client, monkeypatch):
    from ingest import prep, library
    monkeypatch.setattr(prep, "Spotify", FakeSpotify)
    monkeypatch.setattr(prep, "get_valid_token", lambda uid: "tok")
    monkeypatch.setattr(library, "collect_plays", lambda sp, uid: 7)
    monkeypatch.setattr(library, "sync_likes", lambda sp, uid, full: {"new": 0})
    r = client.post("/api/collect").get_json()["data"]
    assert r["plays"] == 7 and r["likes"] == 0 and "prep_job" not in r


def test_suggestions_and_explore(client, monkeypatch):
    # rock_a1 : très écouté, un seul titre connu → à approfondir
    db.execute("DELETE FROM library WHERE user_id = 'u1' AND track_id IN (SELECT id FROM tracks WHERE artist_ids = ?) "
               "AND track_id != 'rock1'", (jdumps(["rock_a1"]),))
    db.executemany("INSERT INTO plays (user_id, played_at, track_id) VALUES ('u1', ?, 'rock1')",
                   [(f"2026-11-{d:02d}T10:00:00Z",) for d in range(1, 29)])
    db.execute("INSERT INTO artists (id, name) VALUES ('rock_a1', 'Rock Artist 1')")
    items = client.get("/api/suggestions").get_json()["data"]
    it = next(i for i in items if i["id"] == "rock_a1")
    assert it["kind"] == "few_known" and it["name"] == "Rock Artist 1"
    # Pas maintenant → disparaît
    client.post("/api/suggestions/dismiss", json={"scope": "artist", "item_id": "rock_a1"})
    assert not any(i["id"] == "rock_a1" for i in client.get("/api/suggestions").get_json()["data"])
    # À explorer : statut posé + recherche lancée en tâche de fond
    from ingest import discovery
    monkeypatch.setattr(discovery, "explore_now", lambda job, uid, sc, iid: {"added": 0})
    r = client.post("/api/explore", json={"scope": "artist", "item_id": "pop_a2", "label": "Pop 2"})
    assert r.status_code == 200
    assert db.fetchone("SELECT status FROM priorities WHERE user_id = 'u1' AND item_id = 'pop_a2'")["status"] == "deepen"


class FakePlayer(FakeSpotify):
    """Lecteur simulé : la file passe avant la suite de la playlist."""
    queue, current, progress, ctx = [], None, 0, None

    def play_context(self, uri, device_id=None):
        pid = uri.split(":")[-1]
        FakePlayer.ctx = uri
        FakePlayer.current = FakeSpotify.playlists[pid]["items"][0]
        FakePlayer.progress = 0

    def add_to_queue(self, tid, device_id=None):
        FakePlayer.queue.append(tid)

    def user_queue(self):
        return [{"id": t} for t in FakePlayer.queue]

    def playback(self):
        return {"item": {"id": FakePlayer.current, "duration_ms": 205000}, "progress_ms": FakePlayer.progress,
                "context": {"uri": FakePlayer.ctx}, "is_playing": True}

    @staticmethod
    def next_track(progress=5000):
        FakePlayer.current = FakePlayer.queue.pop(0)
        FakePlayer.progress = progress


def test_radio_keeps_a_small_lead_detects_skips_and_turns(env, monkeypatch):
    from daily import radio
    monkeypatch.setattr(radio, "get_valid_token", lambda uid: "tok")
    monkeypatch.setattr(radio, "missing_scopes", lambda uid: [])
    FakePlayer.queue, FakePlayer.current = [], None
    sp = FakePlayer()
    # Sans titre choisi ni rien qui joue : le dernier titre écouté (5.36)
    db.execute("INSERT INTO plays (user_id, played_at, track_id) VALUES ('u1', '2026-11-30T10:00:00Z', 'rock1')")
    st = radio.start("u1", None, sp=sp)
    assert st["on"] and st["playlist"] and len(FakePlayer.queue) == radio.LEAD_MAX
    assert st["seed"] == "rock1" and st["context"] is None
    # Écoute complète du premier titre (tick à 190 s), puis titre suivant
    t0 = 1_000_000.0
    radio.tick("u1", sp=sp, now=t0)
    FakePlayer.progress = 190000
    radio.tick("u1", sp=sp, now=t0 + 190)
    FakePlayer.next_track(progress=10000)
    s = radio.tick("u1", sp=sp, now=t0 + 215)
    assert s["skipped"] == 0 and s["streak"] == 0
    assert len(FakePlayer.queue) >= radio.LEAD_MIN  # file complétée
    # Deux skips d'affilée (passés après ~15 s) → changement de direction
    for k in range(2):
        base = t0 + 300 + 100 * k
        FakePlayer.progress = 15000
        radio.tick("u1", sp=sp, now=base)
        FakePlayer.next_track(progress=2000)
        s = radio.tick("u1", sp=sp, now=base + 5)
    assert s["skipped"] == 2 and s["turns"]
    assert db.fetchone("SELECT COUNT(*) AS n FROM skips WHERE user_id = 'u1'")["n"] == 2
    assert len(FakePlayer.queue) >= radio.LEAD_MIN
    # Autre chose joue : la radio se met en veille et n'ajoute rien
    n = len(FakePlayer.queue)
    FakePlayer.current, FakePlayer.ctx = "elsewhere", "spotify:album:x"
    s = radio.tick("u1", sp=sp, now=t0 + 1000)
    assert s["idle"] and len(FakePlayer.queue) == n
    assert not radio.stop("u1")["on"]


def test_radio_text_refines_the_current_request(env, monkeypatch):
    """Ce qu'on écrit pendant l'écoute complète la demande en cours (le fil
    est gardé) ; une demande sans rapport la remplace ; vide : plus rien."""
    from daily import radio
    monkeypatch.setattr(radio, "get_valid_token", lambda uid: "tok")
    monkeypatch.setattr(radio, "missing_scopes", lambda uid: [])
    FakePlayer.queue, FakePlayer.current = [], None
    sp = FakePlayer()
    st = radio.start("u1", None, seed_track="rock1", sp=sp, text="rock calme sans paroles")
    assert st["notes"] == ["rock calme sans paroles"] and st["retained"]
    assert radio.DEFAULTS["scene"] == "strict"
    s = radio.set_text("u1", "plus énergique", sp=sp)
    assert s["text_mode"] == "refine" and s["notes"] == ["rock calme sans paroles", "plus énergique"]
    assert "rock calme" in s["text"] and "énergique" in s["text"]
    s = radio.set_text("u1", "finalement plus doux", sp=sp)
    assert len(s["notes"]) == 3 and "rock calme" in s["text"]
    s = radio.set_text("u1", "du rap des années 90 pour la route", sp=sp)
    assert s["text_mode"] == "new" and s["notes"] == ["du rap des années 90 pour la route"]
    s = radio.set_text("u1", "", sp=sp)
    assert not s["notes"] and not s["retained"]
    # La suite se choisit toujours
    FakePlayer.progress = 190000
    radio.tick("u1", sp=sp, now=2_000_000.0)
    assert len(FakePlayer.queue) >= radio.LEAD_MIN


def test_radio_from_a_track_follows_its_sound(env, monkeypatch):
    """À partir d'un titre, sans moment : lui d'abord, puis des titres qui
    sonnent comme lui (même genre ici), jamais le même artiste deux fois de
    suite ; deux skips → la radio s'éloigne de ce qui a été passé."""
    from daily import radio
    from engine.data import load_catalog
    from engine.params import merged
    monkeypatch.setattr(radio, "get_valid_token", lambda uid: "tok")
    monkeypatch.setattr(radio, "missing_scopes", lambda uid: [])
    FakePlayer.queue = []
    sp = FakePlayer()
    st = radio.start("u1", None, seed_track="rock1", sp=sp)
    assert st["on"] and st["current"]["id"] == "rock1" and st["context"] is None
    assert "rock1" in st["context_label"] or "D'après" in st["context_label"]
    T = load_catalog("u1", merged())["tracks"]
    order = ["rock1"] + FakePlayer.queue
    fams = [T[t]["f"]["family"] for t in FakePlayer.queue]
    assert fams.count(T["rock1"]["f"]["family"]) >= 2
    arts = [tuple(T[t]["artist_ids"]) for t in order]
    assert all(a != b for a, b in zip(arts, arts[1:]))
    t0 = 2_000_000.0
    radio.tick("u1", sp=sp, now=t0)
    for k in range(2):
        base = t0 + 100 * (k + 1)
        FakePlayer.progress = 15000
        radio.tick("u1", sp=sp, now=base)
        FakePlayer.next_track(progress=2000)
        s = radio.tick("u1", sp=sp, now=base + 5)
    assert s["turns"] and radio._state("u1")["drift"] == 1
    assert len(FakePlayer.queue) >= radio.LEAD_MIN


def test_radio_mix_mine_or_discoveries(env, monkeypatch):
    """« Mes titres » : rien d'inconnu. « Découvertes » : que de l'inconnu,
    puis les titres trouvés exprès pour le titre de départ."""
    import json as _json
    from daily import radio
    from ingest import discovery
    monkeypatch.setattr(radio, "get_valid_token", lambda uid: "tok")
    monkeypatch.setattr(radio, "missing_scopes", lambda uid: [])
    rock_ai = db.fetchone("SELECT data FROM track_ai WHERE track_id = 'rock0'")["data"]
    for i in range(10):
        tid = f"disc{i}"
        db.execute("INSERT INTO tracks (id, name, artist_ids, artist_names, album_id, album_name, duration_ms) "
                   "VALUES (?, ?, ?, ?, 'alb_d', 'Album', 205000)", (tid, tid, _json.dumps([f"d_a{i}"]), _json.dumps([f"d {i}"])))
        db.execute("INSERT INTO track_ai (track_id, data, model, version, classified_at) VALUES (?, ?, 'test', 1, '2026-12-01T00:00:00Z')",
                   (tid, rock_ai))
        db.execute("INSERT INTO discovery (user_id, track_id, source, status, added_at) VALUES ('u1', ?, 'x', 'active', '2026-11-30T00:00:00Z')", (tid,))
    db.execute("INSERT INTO tracks (id, name, artist_ids, artist_names, album_id, album_name, duration_ms) "
               "VALUES ('fresh1', 'fresh1', '[\"f_a\"]', '[\"f\"]', 'alb_f', 'Album', 205000)")

    later = []

    class Later:  # le thread réel attend le verrou de la radio : on le lance après
        def __init__(self, target, **kw):
            self.target = target

        def start(self):
            later.append(self.target)
    monkeypatch.setattr(radio.threading, "Thread", Later)
    anchors = []
    monkeypatch.setattr(discovery, "neighbours", lambda sp, uid, anchor, avoid_ids=(), avoid_artists=(), n=8:
                        anchors.append(anchor) or ([{"id": "fresh1", "artist": "f", "dz_artist": "9", "why": "x"}]
                                                   if "fresh1" not in avoid_ids else []))
    from engine.data import invalidate
    FakePlayer.queue = []
    radio.start("u1", None, seed_track="rock1", sp=FakePlayer(), mix="mine")
    assert FakePlayer.queue and all(not t.startswith(("disc", "fresh")) for t in FakePlayer.queue)
    invalidate("u1")
    FakePlayer.queue = []
    st = radio.start("u1", None, seed_track="rock1", sp=FakePlayer(), mix="discover")
    assert st["mix"] == "discover"
    # Découvertes : les voisins du titre de départ ouvrent la file, puis des inconnus
    assert FakePlayer.queue[0] == "fresh1"
    assert all(t.startswith(("disc", "fresh")) for t in FakePlayer.queue)
    assert anchors[0]["artist"] == "rock artist 1"
    # Le titre suivant est gardé : on repart de lui (de proche en proche)
    s = radio._state("u1")
    s["played"], s["current"], s["fresh"] = ["rock1"], "fresh1", []
    radio._save("u1", s)
    radio._maybe_fetch_fresh("u1", s, FakePlayer())
    radio._save("u1", s)
    while later:
        later.pop(0)()
    assert anchors[-1] == {"artist": "f", "dz_artist": "9"}


def test_radio_skips_feed_fatigue(env):
    from engine.data import load_catalog
    from engine.params import merged
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    db.executemany("INSERT INTO skips (user_id, track_id, at, listened_ms, source) VALUES ('u1', 'rock4', ?, 9000, 'radio')",
                   [((now - timedelta(days=d)).strftime("%Y-%m-%dT%H:%M:%SZ"),) for d in range(1, 4)])
    t = load_catalog("u1", merged())["tracks"]["rock4"]
    assert t["skips_21d"] == 3


def _audio(tid, raw):
    import json
    db.execute("""INSERT INTO audio_analysis (track_id, status, source, source_id, preview_url, features, embedding,
                  model, analyzed_at) VALUES (?, 'ok', 'itunes', '1', 'https://example.test/p.m4a', ?, ?, 'x',
                  '2026-12-01T00:00:00Z')""", (tid, json.dumps(raw), json.dumps([0.1 * (hash(tid) % 7)] * 64)))


def test_arbitrage_queue_decide_and_calibration(client):
    from tests.test_audio import PIANO, DISCO
    # rock (IA : énergie 4, chanté) entendu comme du piano calme → désaccord
    _audio("rock1", PIANO)
    _audio("rock2", PIANO)
    _audio("pop1", DISCO)  # pop « modérée » pour l'IA, à fond à l'écoute → désaccord aussi
    _audio("pop2", {**DISCO, "arousal": 5.0, "relaxed": 0.5})  # proche de l'IA → rien
    from engine.data import invalidate
    invalidate("u1")
    r = client.get("/api/arbitrage").get_json()["data"]
    ids = [i["id"] for i in r["items"]]
    assert set(ids) == {"rock1", "rock2", "pop1"} and r["analyzed"] == 4
    feats = {f["feature"] for f in r["items"][0]["features"]}
    assert feats == {"energy", "vocals"}
    # Je tranche : l'écoute a raison sur l'énergie, l'IA sur la voix
    assert client.post("/api/arbitrage", json={"track_id": "rock1", "feature": "energy", "value": 1}
                       ).get_json()["data"]["choice"] == "audio"
    assert client.post("/api/arbitrage", json={"track_id": "rock1", "feature": "vocals", "value": "vocal"}
                       ).get_json()["data"]["choice"] == "ai"
    assert client.post("/api/arbitrage", json={"track_id": "rock2", "feature": "energy", "value": None}
                       ).get_json()["data"]["choice"] == "unsure"
    assert client.post("/api/arbitrage", json={"track_id": "rock2", "feature": "energy", "value": 9}
                       ).status_code == 400
    r = client.get("/api/arbitrage").get_json()["data"]
    left = {(i["id"], f["feature"]) for i in r["items"] for f in i["features"]}
    assert left == {("rock2", "vocals"), ("pop1", "energy")}
    assert r["calibration"]["total"] == 2 and not r["calibration"]["active"]
    t = client.get("/api/track/rock1").get_json()["data"]
    assert t["features"]["energy"]["value"] == 1 and t["features"]["energy"]["source"] == "human"
    assert t["audio"]["energy"] == 1


def test_unanalysed_tracks_still_used(env):
    """Des titres analysés et d'autres pas : tout le monde reste candidat."""
    from tests.test_audio import PIANO
    for i in range(30):
        _audio(f"score{i}", PIANO)
    from engine.data import load_catalog
    from engine.params import merged
    cat = load_catalog("u1", merged())
    with_audio = [t for t in cat["tracks"].values() if t.get("emb")]
    without = [t for t in cat["tracks"].values() if not t.get("emb") and t.get("f")]
    assert len(with_audio) == 30 and len(without) == 150
    gen = env
    from tests.test_flow import FakeJob
    gen.run(FakeJob(), "u1", "2026-12-03", "guided", S("score40", "rock1", discovery="balanced"))
    from db import fetchall
    picked = {r["track_id"] for r in fetchall("SELECT track_id FROM proposals WHERE user_id = 'u1'")}
    assert any(p.startswith("score") and int(p[5:]) >= 30 for p in picked)  # non analysés aussi


def test_jobs_orphaned_by_restart_are_flagged(env):
    import time as _t
    from services import jobs
    db.execute("INSERT INTO jobs (id, status, message, cancelled, updated_at) VALUES ('j1', 'running', 'Composition…', 0, ?)",
               (_t.time(),))
    jobs.mark_orphans()
    j = jobs.get("j1")
    assert j["status"] == "error" and j["interrupted"]


# ------------------------------------------------------------------ 5.15
def test_day_built_from_chosen_tracks(env):
    """Chaque titre choisi le matin donne une playlist qui démarre par lui et
    reste dans son son."""
    gen = env
    s = gen.run(FakeJob(), "u1", "2026-12-01", "guided",
                {"sounds": [{"id": "rock3", "label": "rock3"}, {"id": "score5", "label": "score5"}],
                 "discovery": "balanced"})
    assert [p["context"] for p in s["playlists"]] == ["sound1", "sound2"] and not s["errors"]
    by = {p["context"]: FakeSpotify.playlists[p["spotify_id"]] for p in s["playlists"]}
    # Nom : ce qu'elle contient + quand l'écouter (deviné, jamais demandé)
    assert by["sound1"]["items"][0] == "rock3" and by["sound1"]["name"] == "Jour · Rock pour la route"
    assert by["sound2"]["name"] in ("Jour · Cinématique pour te concentrer", "Jour · Cinématique pour te poser")
    assert by["sound2"]["items"][0] == "score5"
    assert all(t.startswith("rock") for t in by["sound1"]["items"])
    assert all(t.startswith("score") for t in by["sound2"]["items"])


def test_described_moment_adjusts_the_sound(env):
    gen = env
    from engine.params import merged
    p = merged()
    intent = gen.build_intent({"sounds": [{"id": "pop1", "label": "x"}], "time": "long",
                               "_free": {"vocals": "fewer",
                                         "calm": False, "energy_shift": -1, "durations": [], "summary": "en jouant"}},
                              p)
    assert intent["contexts"] == ["sound1"]
    assert intent["moment"] == {"vocals": "fewer"} and intent["energy_shift"] == -1
    assert intent["durations"]["sound1"] > p["durations"]["sound1"]


def test_tracks_that_go_together_share_a_playlist(env):
    """5.16 : cocher 3 titres ne veut pas dire 3 playlists."""
    gen = env
    s = gen.run(FakeJob(), "u1", "2026-12-01", "guided",
                {"sounds": [{"id": "rock3", "label": "rock3"}, {"id": "score5", "label": "score5"},
                            {"id": "rock8", "label": "rock8"}], "discovery": "balanced"})
    assert [p["context"] for p in s["playlists"]] == ["sound1", "sound2"]
    items = FakeSpotify.playlists[s["playlists"][0]["spotify_id"]]["items"]
    assert items[0] == "rock3" and "rock8" in items  # le premier en tête, l'autre dedans
    ex = jloads(db.fetchone("SELECT explain FROM managed_playlists WHERE spotify_id = ?",
                            (s["playlists"][0]["spotify_id"],))["explain"])
    assert ex["from"]["labels"] == ["rock3", "rock8"] and ex["moments"][0] == "drive"


# ------------------------------------------------------------------ 5.17
def test_rules_weigh_and_never_drop_the_starting_track(env, monkeypatch):
    """« Jamais de film » + un titre de film choisi = indication contraire :
    la playlist reste pleine et démarre par lui, même si l'IA le signale."""
    gen = env
    from daily import rules as rules_mod
    rules_mod.save("u1", {"enabled": True, "items": [
        {"id": "r1", "text": "Jamais de musique de film", "on": True, "kind": "exclude", "contexts": [],
         "families": ["film score"], "artists": [], "moods": [], "vocals": [], "languages": [], "energy_min": 0,
         "energy_max": 0, "max_per_artist": 0, "summary": "Pas de musique de film"}]})
    monkeypatch.setattr(gen.rules_mod, "verify", lambda plans, rules, tracks: [
        {"context": p["context"], "track_id": tid, "rule_id": "r1", "why": "film"}
        for p in plans for tid in p["tracks"] if tid.startswith("score")])
    s = gen.run(FakeJob(), "u1", "2026-12-01", "guided",
                {"sounds": [{"id": "score5", "label": "score5"}, {"id": "rock3", "label": "rock3"}],
                 "discovery": "balanced"})
    by = {p["context"]: FakeSpotify.playlists[p["spotify_id"]]["items"] for p in s["playlists"]}
    assert by["sound1"][0] == "score5" and len(by["sound1"]) >= 15
    assert sum(t.startswith("score") for t in by["sound1"]) >= 10  # la règle ne s'applique pas ici
    assert not any(t.startswith("score") for t in by["sound2"])     # mais toujours ailleurs


def test_minimum_fifteen_tracks(env):
    from engine.compose import compose_day
    from engine.data import load_catalog
    from engine.params import merged
    p = merged({"coherence_floor": 0.99, "coherence_relaxed": 0.99})
    cat = load_catalog("u1", p)
    res = compose_day(cat, {"contexts": ["sound1"], "discovery": 0.4, "vibe": "auto",
                            "seeds": {"sound1": {"kind": "track", "id": "pop1", "label": "pop1"}}}, p, seed=1)
    assert len(res[0]["tracks"]) >= 15


def test_several_described_moments_make_several_playlists(env):
    gen = env
    from engine.data import load_catalog
    from engine.params import merged
    p = merged()
    cat = load_catalog("u1", p)
    free = {"vocals": "any", "calm": False, "energy_shift": 0,
            "durations": [], "summary": "focus puis sport",
            "moments": [{"label": "Focus la journée", "context": "focus", "energy_shift": -1, "vocals": "instrumental",
                         "calm": True, "minutes": 120},
                        {"label": "Sport du soir", "context": "workout", "energy_shift": 1, "vocals": "any",
                         "calm": False, "minutes": 45}]}
    intent = gen.build_intent({"sounds": [{"id": "score5", "label": "score5"}], "_free": free}, p, cat)
    assert intent["contexts"] == ["sound1", "sound2"]
    assert intent["moments"]["sound1"]["label"] == "Focus la journée"   # le titre de film va au focus
    assert intent["moments"]["sound2"]["label"] == "Sport du soir"
    assert intent["seeds"]["sound2"]["id"].startswith("rock")            # nouvelle playlist, partie d'un titre qui bouge
    assert intent["durations"]["sound2"] == 45


# ------------------------------------------------------------------ 5.18
def test_crawled_candidates_join_the_discovery_pool(env, monkeypatch):
    from ingest import discovery
    now = "2026-12-03T03:00:00Z"
    db.executemany("""INSERT INTO crawl_candidates (user_id, dz_id, artist, dz_artist, title, isrc, anchor, hop,
                      status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'new', ?)""",
                   [("u1", "d1", "New Band", "9", "Song A", None, "rock artist 1", now),
                    ("u1", "d2", "Other", "8", "Song B", None, "rock artist 1", now),
                    ("u1", "d3", "Ghost", "7", "Nowhere", None, "rock artist 1", now)])
    db.execute("INSERT INTO plays (user_id, track_id, played_at) VALUES ('u1', 'spB', ?)", (now,))
    found = {"Song A": {"id": "spA", "name": "Song A", "artists": [{"name": "New Band"}]},
             "Song B": {"id": "spB", "name": "Song B", "artists": [{"name": "Other"}]}}
    monkeypatch.setattr(discovery, "verify_on_spotify", lambda sp, a, t, isrc=None: found.get(t))
    monkeypatch.setattr(discovery, "store_tracks", lambda tracks, album=None: None)
    r = discovery.resolve_crawl(None, "u1")
    assert r == {"resolved": 3, "added": 1}
    d = db.fetchall("SELECT track_id, source, reason FROM discovery WHERE user_id = 'u1' AND source = 'crawl'")
    assert [x["track_id"] for x in d] == ["spA"] and d[0]["reason"] == "Proche de rock artist 1"
    st = {x["dz_id"]: x["status"] for x in db.fetchall("SELECT dz_id, status FROM crawl_candidates")}
    assert st == {"d1": "added", "d2": "skip", "d3": "skip"}  # déjà écouté / introuvable
    assert discovery.resolve_crawl(None, "u1") == {"resolved": 0}


# ------------------------------------------------------------------ 5.19
def test_refresh_morning_suggestions(client):
    first = client.get("/api/today?day=2026-12-01&hour=9").get_json()["data"]["suggestions"]
    keep = first[0]["id"]
    seen = ",".join(x["id"] for x in first)
    more = client.get(f"/api/today/suggestions?n=8&round=1&exclude={seen}&keep={keep}").get_json()["data"]
    assert more and len(more) <= 8
    assert not {x["id"] for x in more} & {x["id"] for x in first}


def test_norm_keeps_non_latin_titles():
    from util import norm, norm_title
    assert norm("Под одним солнцем") == "под одним солнцем"
    assert norm_title("Под одним солнцем") != norm_title("РАТАТАТАТА")
    assert norm("Beyoncé & JAY-Z") == "beyonce and jay z"


def test_underground_note_holds_back_famous_artists():
    from engine.compose import _note_bonus
    star = {"f": {"family": "hip-hop/rap", "energy": 4}, "fame": 88}
    small = {"f": {"family": "hip-hop/rap", "energy": 4}, "fame": 40}
    note = {"popularity": "underground", "prefer_families": [], "avoid_families": []}
    assert _note_bonus(star, note) < _note_bonus(small, note) - 1


def test_ambient_note_prefers_calm_instrumentals():
    """5.36 : « planant » n'a plus de code à part, il passe par les critères
    généraux (peu de chant, humeurs, style libre). 5.58 : plus de borne
    d'énergie, seule la proximité avec le titre de départ en décide."""
    from engine.compose import _note_bonus, clean_note
    from daily.questions import _keywords
    note = clean_note(_keywords("quelque chose de planant", {}))
    assert note["energy_max"] == 0 and note["genre_free"] and note["vocals"] == "fewer"
    pad = {"id": "a", "f": {"family": "ambient", "energy": 1, "vocals": "instrumental", "heaviness": 1, "lyrics_focus": 0,
                            "moods": ["dreamy"]}}
    song = {"id": "b", "f": {"family": "pop", "energy": 3, "vocals": "vocal", "heaviness": 2, "lyrics_focus": 1}}
    assert _note_bonus(pad, note) > _note_bonus(song, note) + 1.5


def test_my_playlist_from_a_track_is_kept_with_its_settings(env, monkeypatch):
    from daily import from_track as ft
    monkeypatch.setattr(ft, "Spotify", FakeSpotify)
    monkeypatch.setattr(ft, "get_valid_token", lambda uid: "tok")
    monkeypatch.setattr(ft, "interpret_free_text", lambda text: {"prefer_families": ["rock"], "summary": text})
    # Une playlist du jour existe déjà
    env.run(FakeJob(), "u1", "2026-12-01", "guided",
            {"sounds": [{"id": "pop3", "label": "pop3"}], "discovery": "balanced"})
    r = ft.create(FakeJob(), "u1", "rock5", {"minutes": 45, "scene": "strict", "note": "rock doux", "popularity": "underground"})
    row = db.fetchone("SELECT * FROM managed_playlists WHERE spotify_id = ?", (r["spotify_id"],))
    assert row["status"] == "kept"
    ids = jloads(row["track_ids"])
    assert ids[0] == "rock5" and 30 <= r["minutes"] <= 60
    ex = jloads(row["explain"])
    assert ex["settings"]["scene"] == "strict" and "artistes peu connus" in ex["understood"]
    # La génération du matin suivante ne touche pas à une playlist gardée
    env.run(FakeJob(), "u1", "2026-12-02", "guided",
            {"sounds": [{"id": "score3", "label": "score3"}], "discovery": "balanced"})
    assert db.fetchone("SELECT status FROM managed_playlists WHERE spotify_id = ?", (r["spotify_id"],))["status"] == "kept"
    # Recomposée avec d'autres réglages, dans la même playlist Spotify
    r2 = ft.refresh(FakeJob(), "u1", r["spotify_id"], {"minutes": 120})
    assert r2["spotify_id"] == r["spotify_id"] and len(FakeSpotify.playlists[r["spotify_id"]]["items"]) > len(ids)
    ft.delete("u1", r["spotify_id"])
    assert r["spotify_id"] in FakeSpotify.deleted


def test_duels_swap_and_are_remembered(env, monkeypatch, client):
    from daily import duels, edit
    monkeypatch.setattr(duels, "Spotify", FakeSpotify)
    monkeypatch.setattr(duels, "get_valid_token", lambda uid: "tok")
    monkeypatch.setattr(edit, "Spotify", FakeSpotify)
    monkeypatch.setattr(edit, "get_valid_token", lambda uid: "tok")
    s = env.run(FakeJob(), "u1", "2026-12-01", "guided",
                {"sounds": [{"id": "rock3", "label": "rock3"}], "discovery": "balanced"})
    sid = s["playlists"][0]["spotify_id"]
    d = client.get(f"/api/playlists/{sid}/duel").get_json()["data"]
    pair = {x["side"]: x["id"] for x in d["pair"]}
    assert pair["inside"] in FakeSpotify.playlists[sid]["items"] and pair["outside"] not in FakeSpotify.playlists[sid]["items"]
    r = client.post(f"/api/playlists/{sid}/duel", json={**pair, "choice": "outside"}).get_json()["data"]
    assert r["changed"] and pair["outside"] in FakeSpotify.playlists[sid]["items"]
    assert pair["inside"] not in FakeSpotify.playlists[sid]["items"]
    # Retenu : un nouveau duel ne repropose pas la même paire
    d2 = client.get(f"/api/playlists/{sid}/duel").get_json()["data"]
    assert {x["id"] for x in d2["pair"]} != set(pair.values())
    from engine.data import load_catalog
    from engine.params import merged
    assert ("rock3", pair["outside"], pair["inside"]) in load_catalog("u1", merged())["duels"]


# ------------------------------------------------------------------ 5.24
def test_cleanup_removes_only_dated_and_orphan_data(env):
    from ingest import cleanup
    old = "2024-01-01T00:00:00Z"
    db.execute("INSERT INTO jobs (id, status, cancelled, updated_at) VALUES ('j-old', 'done', 0, 1000)")
    db.execute("INSERT INTO jobs (id, status, cancelled, updated_at) VALUES ('j-run', 'running', 0, 1000)")
    # Titre que plus rien ne référence, avec sa fiche ; un autre encore proposé
    db.executemany("INSERT INTO tracks (id, name, artist_ids, artist_names, updated_at) VALUES (?, ?, ?, ?, ?)",
                   [("lost", "Lost", jdumps(["ghost_a"]), jdumps(["Ghost"]), old),
                    ("kept", "Kept", jdumps(["ghost_b"]), jdumps(["Kept"]), old)])
    db.execute("INSERT INTO track_ai (track_id, data, model, version, classified_at) VALUES ('lost', '{}', 't', 1, ?)", (old,))
    db.execute("INSERT INTO proposals (user_id, playlist_id, track_id, day, proposed_at) VALUES ('u1', 'p', 'kept', ?, ?)",
               ("2026-11-30", old))
    db.executemany("INSERT INTO artists (id, name) VALUES (?, ?)", [("ghost_a", "Ghost"), ("ghost_b", "Kept")])
    db.execute("INSERT INTO artist_related (artist_id, rel_dz, rel_name, rel_norm, rank) VALUES ('ghost_a', '1', 'X', 'x', 1)")
    db.executemany("""INSERT INTO crawl_candidates (user_id, dz_id, artist, title, anchor, hop, status, created_at)
                      VALUES ('u1', ?, 'A', 'T', 'B', 1, ?, ?)""", [("c1", "skip", old), ("c2", "added", old)])
    res = cleanup.run(force=True)
    assert res["tracks"] == 1 and res["artists"] == 1 and res["jobs"] == 1 and res["crawl"] == 1
    assert not db.fetchone("SELECT 1 AS x FROM track_ai WHERE track_id = 'lost'")
    assert db.fetchone("SELECT 1 AS x FROM tracks WHERE id = 'kept'")
    assert db.fetchone("SELECT 1 AS x FROM jobs WHERE id = 'j-run'")
    assert not db.fetchone("SELECT 1 AS x FROM artist_related WHERE artist_id = 'ghost_a'")
    assert [r["dz_id"] for r in db.fetchall("SELECT dz_id FROM crawl_candidates")] == ["c2"]
    assert db.fetchone("SELECT COUNT(*) AS n FROM library")["n"] == 180   # tes likes ne bougent jamais
    assert cleanup.run() == {"skipped": True}                             # une fois par jour


def test_stats_endpoint(client):
    r = client.get("/api/stats?days=180").get_json()["data"]
    assert r["days"] == 180 and {"top_tracks", "top_artists", "discovered_tracks", "liked_thanks"} <= set(r)


def test_track_reviewed_by_others_is_shown(client):
    from db import execute
    t = client.get("/api/track/score1").get_json()["data"]
    assert t["others_reviewed"] == 0
    execute("INSERT INTO track_reviews (user_id, track_id, reviewed_at) VALUES ('someone-else', 'score1', '2026-01-01')")
    t = client.get("/api/track/score1").get_json()["data"]
    assert t["others_reviewed"] == 1
    items = client.get("/api/browse?kind=track&q=score").get_json()["data"]["items"]
    assert any(i["id"] == "score1" and i["others"] for i in items)


def test_same_song_with_article_or_plural_is_a_duplicate():
    """5.37 : « Les nains de jardin » et « Nains de jardins » (Merzhin) sont
    la même chanson ; deux titres différents du même artiste ne le sont pas."""
    from engine.compose import _Songs
    s = _Songs()
    s.add({"name": "Les nains de jardin", "artist_names": ["Merzhin"]})
    assert s.has({"name": "Nains de jardins", "artist_names": ["Merzhin"]})
    assert not s.has({"name": "L'hacienda", "artist_names": ["Merzhin"]})


# ------------------------------------------------------------------ 5.38
def test_theme_holds_even_when_it_makes_the_playlist_shorter(env, monkeypatch):
    """« Musique bretonne » : seuls quelques titres collent ; les autres
    (notés 0 par l'IA) n'entrent pas pour faire la durée."""
    from daily import from_track as ft, theme
    monkeypatch.setattr(ft, "Spotify", FakeSpotify)
    monkeypatch.setattr(ft, "get_valid_token", lambda uid: "tok")
    monkeypatch.setattr(ft, "interpret_free_text", lambda text: {"theme": "Rock doux", "summary": text})
    on = ["rock1", "rock2", "rock3", "rock4", "rock6", "rock7"]
    monkeypatch.setattr(theme, "find_tracks", lambda *a, **k: on)
    monkeypatch.setattr(theme, "known_ids", lambda uid, th: on)
    monkeypatch.setattr(theme, "score", lambda tracks, ids, th, req="", style="": {i: (3 if i in on + ["rock5"] else 0) for i in ids})
    r = ft.create(FakeJob(), "u1", "rock5", {"minutes": 90, "scene": "near", "note": "rock doux"})
    ids = jloads(db.fetchone("SELECT track_ids FROM managed_playlists WHERE spotify_id = ?", (r["spotify_id"],))["track_ids"])
    assert ids[0] == "rock5" and set(ids) <= set(on + ["rock5"])
    # 5.39 : un remplaçant colle aussi au thème, et n'est pas une autre
    # version d'un morceau déjà là
    from daily import edit
    from engine.data import invalidate
    monkeypatch.setattr(edit, "Spotify", FakeSpotify)
    monkeypatch.setattr(edit, "get_valid_token", lambda uid: "tok")
    spare = [x for x in on if x not in ids]
    if spare:
        name = db.fetchone("SELECT name, artist_names FROM tracks WHERE id = ?", (ids[1],))
        for x in spare:
            db.execute("UPDATE tracks SET name = ?, artist_names = ? WHERE id = ?",
                       ("Les " + name["name"] + "s", name["artist_names"], x))
        invalidate("u1")
    out = edit.remove_from_playlist("u1", r["spotify_id"], ids[-1], "here_excluded")
    assert out["replacement"] is None


# ------------------------------------------------------------------ 5.41
def test_sung_setting_keeps_instrumentals_out(env, monkeypatch):
    """« Chanté » coché : un thème qui compte des instrumentaux (bagadoù)
    ne les fait pas entrer, même pour faire la durée."""
    from daily import from_track as ft, theme
    monkeypatch.setattr(ft, "Spotify", FakeSpotify)
    monkeypatch.setattr(ft, "get_valid_token", lambda uid: "tok")
    monkeypatch.setattr(ft, "interpret_free_text", lambda text: {"theme": "Rock doux", "summary": text})
    on = ["rock1", "rock2", "rock3", "rock4", "score1", "score2", "score3", "score4"]
    monkeypatch.setattr(theme, "find_tracks", lambda *a, **k: on)
    monkeypatch.setattr(theme, "known_ids", lambda uid, th: on)
    monkeypatch.setattr(theme, "score", lambda tracks, ids, th, req="", style="": {i: (3 if i in on + ["rock5"] else 0) for i in ids})
    r = ft.create(FakeJob(), "u1", "rock5", {"minutes": 90, "scene": "near", "vocals": "vocal", "note": "rock doux"})
    ids = jloads(db.fetchone("SELECT track_ids FROM managed_playlists WHERE spotify_id = ?", (r["spotify_id"],))["track_ids"])
    assert ids[0] == "rock5" and not [i for i in ids if i.startswith("score")]


def test_old_plays_fade_so_a_forgotten_track_can_come_back(client):
    from datetime import datetime, timedelta, timezone
    from engine import familiar
    now = datetime.now(timezone.utc)
    rows = [("u1", f"2019-0{m}-10T10:00:00.000Z", "old5", 200000) for m in range(1, 6)]
    rows.append(("u1", (now - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%S.000Z"), "new1", 200000))
    rows.append(("u1", (now - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%S.000Z"), "skip1", 8000))
    db.executemany("INSERT INTO plays (user_id, played_at, track_id, ms_played) VALUES (?, ?, ?, ?)", rows)
    # 5 écoutes en 2019 : oublié, mais une redécouverte ; 1 écoute cette semaine : connu ;
    # un passage de 8 s ne compte pas
    assert familiar.remembered("u1", ["old5", "new1", "skip1"]) == {"new1"}
    sc = familiar.scores("u1", ["old5", "new1"])
    assert familiar.is_rediscovery(sc["old5"]) and sc["old5"]["last"].startswith("2019")
    assert not familiar.is_rediscovery(sc["new1"])


# ------------------------------------------------------------------ 5.46
def test_daily_and_from_a_track_go_through_the_same_steps(env, monkeypatch):
    """Playlist du jour, depuis un titre, « Refaire » : mêmes étapes
    (chercher, composer, vérifier), rien de propre à l'une ou l'autre."""
    from daily import pipeline, from_track as ft
    monkeypatch.setattr(ft, "Spotify", FakeSpotify)
    monkeypatch.setattr(ft, "get_valid_token", lambda uid: "tok")
    monkeypatch.setattr(ft, "interpret_free_text", lambda text: {"summary": text})
    calls = []
    real_gather, real_refine = pipeline.gather, pipeline.refine

    def gather(job, sp, uid, params, catalog, rc):
        calls.append(("gather", rc["seed"], rc["scene"]))
        return real_gather(job, sp, uid, params, catalog, rc)

    def refine(job, sp, uid, params, catalog, intent, plans, recompose, requests=None, rules=None):
        calls.append(("refine", tuple(sorted(p["context"] for p in plans))))
        return real_refine(job, sp, uid, params, catalog, intent, plans, recompose, requests, rules)
    monkeypatch.setattr(pipeline, "gather", gather)
    monkeypatch.setattr(pipeline, "refine", refine)
    env.run(FakeJob(), "u1", "2026-12-01", "guided", S("rock1", discovery="balanced"))
    assert [c[0] for c in calls] == ["gather", "refine"] and calls[0][1:] == ("rock1", "near")
    calls.clear()
    r = ft.create(FakeJob(), "u1", "rock5", {"minutes": 45, "scene": "strict"})
    assert [c[0] for c in calls] == ["gather", "refine"] and calls[0][1:] == ("rock5", "strict")
    calls.clear()
    ft.refresh(FakeJob(), "u1", r["spotify_id"])
    assert [c[0] for c in calls] == ["gather", "refine"]


def test_morning_text_goes_only_to_the_playlist_it_is_about(env, monkeypatch):
    """« Des musiques bretonnes type Matmatah » ne transforme pas la playlist
    de Hans Zimmer : l'IA dit à quelle playlist la demande se rapporte."""
    from daily import questions
    gen = env
    seen = {}

    def scope(text, playlists):
        seen["n"] = len(playlists)
        return [i for i, d in enumerate(playlists) if "rock1" in d or "Rock" in d or "rock" in d][:1]
    monkeypatch.setattr(questions, "scope_free_text", scope)
    monkeypatch.setattr(gen, "interpret_free_text",
                        lambda text: {"prefer_families": ["rock"], "summary": text} if "breton" in text else {})
    s = gen.run(FakeJob(), "u1", "2026-12-01", "guided",
                S("score1", "rock1", discovery="balanced", free_text="musiques bretonnes"))
    assert seen["n"] == 2 and len(s["playlists"]) == 2
    rows = {jloads(r["explain"])["from"]["id"]: jloads(r["explain"]) for r in db.fetchall(
        "SELECT explain FROM managed_playlists WHERE status = 'active'")}
    assert rows["rock1"]["from"].get("note") == "musiques bretonnes"
    assert not rows["score1"]["from"].get("note")
    assert not ((rows["score1"]["intent"].get("notes") or {}).get(
        next(c for c, sd in rows["score1"]["intent"]["seeds"].items() if sd["id"] == "score1")) or {}).get("prefer_families")


# ------------------------------------------------------------------ 5.49
def test_any_written_request_is_checked_track_by_track(env, monkeypatch):
    """« Mélancolique mais pas déprimant » n'est pas un thème : chaque titre
    est quand même jugé contre la demande, et ce qui la contredit n'entre pas,
    ni à la création ni en remplacement."""
    from daily import from_track as ft, theme, edit
    monkeypatch.setattr(ft, "Spotify", FakeSpotify)
    monkeypatch.setattr(ft, "get_valid_token", lambda uid: "tok")
    monkeypatch.setattr(ft, "interpret_free_text", lambda text: {"moods": ["melancholic"], "summary": text})
    bad = {"rock1", "rock2", "rock3", "rock4"}
    asked = []

    def fit(tracks, ids, request):
        asked.append(request)
        return {i: (0 if i in bad else 2) for i in ids}
    monkeypatch.setattr(theme, "fit", fit)
    r = ft.create(FakeJob(), "u1", "rock5", {"minutes": 45, "scene": "near", "note": "mélancolique mais pas déprimant"})
    ids = jloads(db.fetchone("SELECT track_ids FROM managed_playlists WHERE spotify_id = ?", (r["spotify_id"],))["track_ids"])
    assert asked and asked[0] == "mélancolique mais pas déprimant"
    assert ids[0] == "rock5" and not bad & set(ids)
    monkeypatch.setattr(edit, "Spotify", FakeSpotify)
    monkeypatch.setattr(edit, "get_valid_token", lambda uid: "tok")
    out = edit.remove_from_playlist("u1", r["spotify_id"], ids[-1], "here_excluded")
    assert out["replacement"] not in bad


def test_starting_from_another_edition_of_a_liked_track(env, monkeypatch):
    """La recherche rend souvent une autre édition (single, album) d'un titre
    liké : la playlist part de ton édition au lieu d'échouer (« pas encore
    classé »)."""
    from daily import from_track as ft
    monkeypatch.setattr(ft, "Spotify", FakeSpotify)
    monkeypatch.setattr(ft, "get_valid_token", lambda uid: "tok")
    row = db.fetchone("SELECT name, artist_ids, artist_names FROM tracks WHERE id = 'rock5'")
    db.execute("INSERT INTO tracks (id, name, artist_ids, artist_names, duration_ms, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
               ("rock5single", row["name"], row["artist_ids"], row["artist_names"], 200000, "2026-01-01"))
    db.execute("INSERT INTO track_ai (track_id, data, model, version, classified_at) "
               "SELECT 'rock5single', data, model, version, classified_at FROM track_ai WHERE track_id = 'rock5'")
    r = ft.create(FakeJob(), "u1", "rock5single", {"minutes": 45})
    ids = jloads(db.fetchone("SELECT track_ids FROM managed_playlists WHERE spotify_id = ?", (r["spotify_id"],))["track_ids"])
    assert ids[0] == "rock5"


def test_screens_get_the_last_catalog_while_it_is_rebuilt(env, monkeypatch):
    """5.50 : passé 10 min, ou après une collecte, l'écran reçoit la copie
    connue tout de suite et le catalogue est relu en arrière-plan."""
    import threading
    import time as _t
    from engine import data
    built = []
    release = threading.Event()

    def fake_load(uid, params, with_meta=False):
        if built:
            release.wait(5)
        built.append(1)
        return {"n": len(built)}
    monkeypatch.setattr(data, "load_catalog", fake_load)
    monkeypatch.setattr(data, "_CACHE", {})
    assert data.cached_catalog("u1", {})["n"] == 1
    monkeypatch.delenv("MUSESTER_TESTING")
    data.invalidate("u1")
    t0 = _t.monotonic()
    assert data.cached_catalog("u1", {})["n"] == 1       # copie connue, sans attendre
    assert _t.monotonic() - t0 < 1
    release.set()
    for _ in range(50):
        if data._CACHE["u1"][2]["n"] == 2:
            break
        _t.sleep(0.05)
    assert data.cached_catalog("u1", {})["n"] == 2        # la nouvelle copie a pris le relais


def test_ai_tokens_are_counted_per_day_and_kind(env):
    from services import llm
    llm._record("songs", "gpt-6.1-terra", 1000, 400, 500)
    llm._record("songs", "gpt-6.1-terra", 1000, 0, 500)
    row = db.fetchone("SELECT calls, input, cached, output FROM llm_usage WHERE name = 'songs'")
    assert (row["calls"], row["input"], row["cached"], row["output"]) == (2, 2000, 400, 1000)
    assert abs(llm.cost("gpt-6.1-terra", 2000, 400, 1000) - (1600 * 1 + 400 * 0.05 + 1000 * 5) / 1e6) < 1e-12


def _sp_track(tid, title, artist, aid, pop=50):
    return {"id": tid, "name": title, "popularity": pop, "artists": [{"id": aid, "name": artist}],
            "album": {"id": "al" + tid, "name": title, "album_type": "single"}}


def test_homonym_artists_are_not_mixed(env):
    """5.51 : deux artistes « Nova » sur Spotify. Le titre que l'IA cite
    désigne le bon ; sans titre vérifié, on ne devine pas."""
    from ingest.scene_fill import _artist_tracks
    mine = [_sp_track("a1", "Lune froide", "Nova", "good"), _sp_track("a2", "Nuit blanche", "Nova", "good", 40)]
    other = [_sp_track("b1", "Party Hard", "Nova", "bad", 90), _sp_track("b2", "Club Mix", "Nova", "bad", 80)]

    class SP:
        def search_tracks(self, q, limit=10):
            if "Lune froide" in q:
                return [mine[0]]
            return other + mine if q.startswith("artist:") else []
    got = _artist_tracks(SP(), "Nova", ["Lune froide"], 3)
    assert [t["id"] for t in got] == ["a1", "a2"]
    assert _artist_tracks(SP(), "Nova", [], 3) == []


def test_deezer_homonym_picked_by_known_titles(env, monkeypatch):
    from ingest import discovery as d
    db.execute("""INSERT INTO tracks (id, name, artist_ids, artist_names, album_id, album_name, release_date,
                  duration_ms, popularity, explicit, isrc, updated_at)
                  VALUES ('t1', 'Lune froide', '["good"]', '["Nova"]', 'al', 'al', '2020', 1, 1, 0, NULL, 'x')""")
    monkeypatch.setattr(d.deezer, "search_artist", lambda n: [{"id": 1, "name": "Nova"}, {"id": 2, "name": "NOVA"}])
    monkeypatch.setattr(d.deezer, "artist_top", lambda i, limit=25:
                        [{"title": "Party Hard"}] if i == 1 else [{"title": "Lune Froide"}])
    assert d.pick_deezer_artist("Nova", "good") == "2"
    monkeypatch.setattr(d.deezer, "artist_top", lambda i, limit=25: [{"title": "Autre"}])
    assert d.pick_deezer_artist("Nova", "good") is None


def test_a_replacement_is_checked_against_the_request(monkeypatch):
    """5.51 : un remplaçant jamais noté pour ta demande est noté ; s'il la
    contredit, on en prend un autre."""
    from daily import edit, theme
    order = iter(["x_bad", "x_good"])
    seen = []

    def fake_pick(catalog, intent, params, ctx, th, rest, excluded=(), **kw):
        seen.append(set(excluded))
        return next(order), {"cat": "favorite"}
    monkeypatch.setattr(edit, "pick_replacement", fake_pick)
    monkeypatch.setattr(theme, "fit", lambda tracks, ids, req: {i: (0 if i == "x_bad" else 3) for i in ids})
    intent = {"notes": {"sound1": {"ask": "pour coder concentré", "ask_scores": {"a": 3}}}}
    got, _ = edit.checked_replacement({"tracks": {}}, intent, {}, "sound1", "pop", [], excluded={"old"})
    assert got == "x_good"
    assert "x_bad" in seen[1]
    assert intent["notes"]["sound1"]["ask_scores"] == {"a": 3, "x_bad": 0, "x_good": 3}


def test_radio_checks_any_written_request_track_by_track(env, monkeypatch):
    """5.51 : une demande écrite à la radio (pas seulement un thème) est
    vérifiée titre par titre ; ce qui la contredit ne passe pas."""
    from daily import radio, theme
    monkeypatch.setattr(radio, "get_valid_token", lambda uid: "tok")
    monkeypatch.setattr(radio, "missing_scopes", lambda uid: [])
    asked = []

    def fake_fit(tracks, ids, request):
        asked.append(request)
        return {i: (0 if i in banned else 2) for i in ids}
    monkeypatch.setattr(theme, "fit", fake_fit)
    # Sans vérification, la radio passerait d'abord ces titres-là
    banned = set()
    FakePlayer.queue, FakePlayer.current = [], None
    radio.start("u1", None, seed_track="rock1", sp=FakePlayer())
    banned = set(FakePlayer.queue)
    assert banned
    radio.stop("u1")
    FakePlayer.queue, FakePlayer.current = [], None
    radio.start("u1", None, seed_track="rock1", sp=FakePlayer(), text="rock calme pour lire")
    assert asked and "lire" in asked[0]
    assert FakePlayer.queue and not set(FakePlayer.queue) & banned


def test_morning_grouping_is_shown_and_can_be_split(client):
    """5.52 : avant de composer, l'app montre les titres cochés qui
    partageront une playlist ; « Séparer » leur donne chacun la leur."""
    pick = [{"id": "rock1"}, {"id": "rock2"}, {"id": "score1"}]
    g = client.post("/api/today/groups", json={"sounds": pick}).get_json()["data"]
    together = [x["ids"] for x in g if len(x["ids"]) > 1]
    assert together and set(together[0]) == {"rock1", "rock2"}
    apart = [{**x, "apart": x["id"] in together[0]} for x in pick]
    g = client.post("/api/today/groups", json={"sounds": apart}).get_json()["data"]
    assert all(len(x["ids"]) == 1 for x in g) and len(g) == 3
    from daily import generate as gen
    from engine.data import load_catalog
    from engine.params import merged
    intent = gen.build_intent({"sounds": [{**x, "label": x["id"]} for x in apart]}, merged(),
                              load_catalog("u1", merged()))
    assert len(intent["contexts"]) == 3


def test_daily_playlists_hold_their_scene_like_one_from_a_track(env):
    """5.53 : avec un index de scène, une playlist du jour est composée en
    « sa scène et ses voisines », comme depuis un titre (et comme la
    recherche la traite), plus en « ouvert »."""
    from engine.data import load_catalog
    from engine.params import merged
    from engine.scene import build_index
    gen = env
    cat = load_catalog("u1", merged())
    assert "scene" not in gen.build_intent(S("rock1"), merged(), cat)["seeds"]["sound1"]
    cat["_scene_idx"] = {**build_index(cat), "has_scenes": True}
    assert gen.build_intent(S("rock1"), merged(), cat)["seeds"]["sound1"]["scene"] == "near"


def test_changes_made_in_spotify_are_kept(env, monkeypatch):
    """5.54 : un titre ajouté à la main dans Spotify reste (même après
    « Refaire »), un titre retiré dans Spotify ne revient pas ; la collecte
    horaire relit aussi les playlists."""
    from daily import from_track as ft, playlist_sync as ps
    monkeypatch.setattr(ft, "Spotify", FakeSpotify)
    monkeypatch.setattr(ft, "get_valid_token", lambda uid: "tok")
    r = ft.create(FakeJob(), "u1", "rock5", {"minutes": 45, "scene": "strict"})
    sid = r["spotify_id"]
    ids = jloads(db.fetchone("SELECT track_ids FROM managed_playlists WHERE spotify_id = ?", (sid,))["track_ids"])
    gone = ids[2]
    assert "score3" not in ids
    FakeSpotify.playlists[sid]["items"] = [t for t in ids if t != gone][:3] + ["score3"] + \
        [t for t in ids if t != gone][3:]
    ft.refresh(FakeJob(), "u1", sid)
    now = FakeSpotify.playlists[sid]["items"]
    assert "score3" in now and gone not in now and now[0] == "rock5"
    ex = jloads(db.fetchone("SELECT explain FROM managed_playlists WHERE spotify_id = ?", (sid,))["explain"])
    assert ex["user_added"] == ["score3"] and gone in ex["removed"]
    assert ex["explain"]["score3"]["why"] == [ps.WHY]
    # Collecte horaire : un nouvel ajout est vu sans rien faire dans l'app
    FakeSpotify.playlists[sid]["items"] = now + ["score4"]
    assert ps.pull_all("u1", FakeSpotify())["added"] == 1
    row = db.fetchone("SELECT track_ids, explain FROM managed_playlists WHERE spotify_id = ?", (sid,))
    assert jloads(row["track_ids"])[-1] == "score4" and "score4" in jloads(row["explain"])["user_added"]
    # Rien de changé : rien à faire ; Spotify illisible : on ne conclut rien
    assert ps.pull("u1", FakeSpotify(), sid) == {}
    FakeSpotify.playlists.pop(sid)
    assert ps.pull("u1", FakeSpotify(), sid) == {}


def test_a_theme_request_is_also_checked_as_a_whole(env, monkeypatch):
    """5.55 : « musiques bretonnes cultes des années 90 » : le thème juge
    « est-ce breton ? », la demande entière juge « culte, années 90 ». Un
    titre breton mais obscur ne passe plus."""
    from daily import from_track as ft, theme
    monkeypatch.setattr(ft, "Spotify", FakeSpotify)
    monkeypatch.setattr(ft, "get_valid_token", lambda uid: "tok")
    monkeypatch.setattr(ft, "interpret_free_text",
                        lambda text: {"theme": "Musique bretonne", "summary": text, "prefer_families": ["rock"]})
    monkeypatch.setattr(theme, "score", lambda tracks, ids, th, req="", style="": {i: 3 for i in ids})
    asked = []

    def fit(tracks, ids, request):
        asked.append(request)
        return {i: (0 if i in ("rock3", "rock4") else 3) for i in ids}
    monkeypatch.setattr(theme, "fit", fit)
    r = ft.create(FakeJob(), "u1", "rock1", {"minutes": 45, "scene": "near", "note": "musiques bretonnes cultes"})
    ids = FakeSpotify.playlists[r["spotify_id"]]["items"]
    assert asked and asked[0] == "musiques bretonnes cultes"
    assert "rock3" not in ids and "rock4" not in ids


def test_classics_means_the_songs_themselves_are_known(env, monkeypatch):
    """5.55 : « cultes » / « connus » : un titre que Spotify classe très peu
    écouté n'entre pas, même d'un artiste connu."""
    from daily import from_track as ft
    monkeypatch.setattr(ft, "Spotify", FakeSpotify)
    monkeypatch.setattr(ft, "get_valid_token", lambda uid: "tok")
    monkeypatch.setattr(ft, "interpret_free_text", lambda text: {"popularity": "known", "summary": text})
    db.execute("UPDATE tracks SET popularity = 60")
    low = ["rock18", "rock15", "rock12", "rock19", "rock25", "rock10"]  # pris sans la demande
    db.execute(f"UPDATE tracks SET popularity = 5 WHERE id IN ({','.join('?' * len(low))})", low)
    r = ft.create(FakeJob(), "u1", "rock1", {"minutes": 45, "scene": "near", "note": "les classiques"})
    ids = FakeSpotify.playlists[r["spotify_id"]]["items"]
    assert len(ids) >= 5 and not set(low) & set(ids)


def test_table_copies_only_reread_what_changed(client):
    """5.59 : analyses audio et proches d'artistes gardés en mémoire ; seules
    les nouvelles analyses sont relues, les proches quand la table change."""
    from engine import tablecache as tc
    tc._FORCE["on"] = True
    tc.clear()
    try:
        _audio("a1", {"x": 1})
        assert set(tc.audio_rows()) == {"a1"}
        db.execute("""INSERT INTO audio_analysis (track_id, status, features, embedding, analyzed_at)
                      VALUES ('a2', 'ok', '{}', '[]', '2026-12-02T00:00:00Z')""")
        assert set(tc.audio_rows()) == {"a1", "a2"}
        db.execute("UPDATE audio_analysis SET status = 'error', analyzed_at = '2026-12-03T00:00:00Z' WHERE track_id = 'a1'")
        assert set(tc.audio_rows()) == {"a2"}
        db.execute("INSERT INTO artist_related (artist_id, rel_dz, rel_name, rel_norm, rank) VALUES ('x', '1', 'Y', 'y', 2)")
        assert tc.related_rows() == [("x", "y", 2)]
        db.execute("INSERT INTO artist_related (artist_id, rel_dz, rel_name, rel_norm, rank) VALUES ('x', 'ai:2', 'Z', 'z', 3)")
        db.execute("INSERT INTO artist_related (artist_id, rel_dz, rel_name, rel_norm, rank) VALUES ('x', '3', 'W', 'w', 1)")
        assert sorted(tc.related_rows()) == [("x", "w", 1), ("x", "y", 2)]
    finally:
        tc._FORCE["on"] = False
        tc.clear()


def test_reserve_is_capped_per_scene(client):
    """5.61 : plus de recherche de fond autour d'un artiste dont la scène a
    déjà assez de titres jamais proposés ; une scène peu fournie, oui."""
    from ingest import reserve as R
    db.execute("INSERT INTO subgenre_scenes (subgenre, scene, updated_at) VALUES ('metalcore', 'Metalcore', 'x')")
    db.execute("INSERT INTO subgenre_scenes (subgenre, scene, updated_at) VALUES ('celtic rock', 'Rock celtique', 'x')")
    rows = [("m%d" % i, "Band%d" % (i % 5), "metalcore") for i in range(R.SCENE_TARGET)] + [("c1", "Matmatah", "celtic rock")]
    for tid, artist, sg in rows:
        db.execute("INSERT INTO tracks (id, name, artist_ids, artist_names) VALUES (?, ?, '[]', ?)",
                   (tid, tid, jdumps([artist])))
        db.execute("INSERT INTO track_ai (track_id, data, classified_at) VALUES (?, ?, 'x')",
                   (tid, jdumps({"subgenre": sg})))
        db.execute("""INSERT INTO discovery (user_id, track_id, source, added_at) VALUES ('u1', ?, 'crawl', 'x')""", (tid,))
    res = R.Reserve("u1")
    assert res.by_scene["Metalcore"] == R.SCENE_TARGET
    assert not res.artist_ok("Band1") and res.artist_ok("Matmatah") and res.artist_ok("Inconnu")
    assert not res.subgenre_ok("metalcore") and res.subgenre_ok("celtic rock")
    # Un titre déjà proposé ne compte plus dans la réserve
    db.execute("""INSERT INTO proposals (user_id, playlist_id, track_id, day, proposed_at, category, position)
                  VALUES ('u1', 'p', 'm0', '2026-12-01', '2026-12-01T00:00:00Z', 'new_artist', 0)""")
    assert R.Reserve("u1").artist_ok("Band1")
