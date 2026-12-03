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


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "SQLITE_PATH", str(tmp_path / "t.db"))
    if db.DATABASE_URL:  # exécution contre un Postgres de test jetable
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


def test_generate_regenerate_and_retention(env):
    gen = env
    s = gen.run(FakeJob(), "u1", "2026-12-01", "guided", {"contexts": ["focus", "drive"], "discovery": "balanced"})
    assert len(s["playlists"]) == 2 and not s["errors"]
    assert FakeSpotify.created == 2
    names = sorted(p["name"] for p in FakeSpotify.playlists.values())
    assert all(n.endswith("— 01/12/2026") for n in names)

    # Régénération d'une seule playlist : même playlist Spotify, contenu remplacé
    focus_id = next(p["spotify_id"] for p in s["playlists"] if p["context"] == "focus")
    before = list(FakeSpotify.playlists[focus_id]["items"])
    s2 = gen.run(FakeJob(), "u1", "2026-12-01", "guided", None, "focus")
    assert FakeSpotify.created == 2
    assert s2["playlists"][0]["spotify_id"] == focus_id
    assert FakeSpotify.playlists[focus_id]["items"] != before
    row = db.fetchone("SELECT regen_count FROM managed_playlists WHERE spotify_id = ?", (focus_id,))
    assert row["regen_count"] == 1

    # Régénération complète avec d'autres réponses : focus réutilisée, drive supprimée, workout créée
    s3 = gen.run(FakeJob(), "u1", "2026-12-01", "guided", {"contexts": ["focus", "workout"], "discovery": "explore"})
    assert FakeSpotify.created == 3
    assert any(p["spotify_id"] == focus_id for p in s3["playlists"])
    assert len(s3["removed"]) == 1 and len(FakeSpotify.deleted) == 1

    # Jours suivants : rétention 3 jours
    for day in ("2026-12-02", "2026-12-03"):
        gen.run(FakeJob(), "u1", day, "guided", {"contexts": ["focus"], "discovery": "balanced"})
    assert len(FakeSpotify.deleted) == 1  # 01/12 toujours conservé le 03/12
    s5 = gen.run(FakeJob(), "u1", "2026-12-04", "guided", {"contexts": ["focus"], "discovery": "balanced"})
    assert len(s5["expired"]) == 2  # la salve du 01/12 (2 playlists) part le 04/12

    # Interruption : rien jusqu'au 10/12 → les deux dernières salves (03 et 04) restent
    s6 = gen.run(FakeJob(), "u1", "2026-12-10", "guided", {"contexts": ["focus"], "discovery": "balanced"})
    expired_days = {n.split("— ")[1] for n in s6["expired"]}
    assert expired_days == {"02/12/2026"}

    # Propositions enregistrées
    n = db.fetchone("SELECT COUNT(*) AS n FROM proposals WHERE user_id = 'u1'")["n"]
    assert n > 0


def test_playlist_deleted_by_user_is_recreated(env):
    gen = env
    s = gen.run(FakeJob(), "u1", "2026-12-01", "guided", {"contexts": ["focus"], "discovery": "balanced"})
    pid = s["playlists"][0]["spotify_id"]
    FakeSpotify.playlists.pop(pid)  # supprimée à la main dans Spotify
    s2 = gen.run(FakeJob(), "u1", "2026-12-01", "again")
    assert s2["playlists"][0]["spotify_id"] != pid
    assert db.fetchone("SELECT status FROM managed_playlists WHERE spotify_id = ?", (pid,))["status"] == "gone"


def test_auto_mode_uses_habits(env):
    gen = env
    gen.run(FakeJob(), "u1", "2026-11-25", "guided", {"contexts": ["focus", "drive"], "discovery": "balanced"})
    s = gen.run(FakeJob(), "u1", "2026-12-02", "auto")
    assert {p["context"] for p in s["playlists"]} == {"focus", "drive"}


def test_rules_violations_are_replaced(env, monkeypatch):
    gen = env
    from daily import rules as rules_mod
    rules_mod.add("u1", "pas de cet artiste")
    flagged = {}

    def fake_verify(plans, rules, tracks):
        out = []
        for p in plans:
            target = tracks[p["tracks"][0]]["artist_names"][0]
            for tid in p["tracks"]:
                if target in tracks[tid]["artist_names"]:
                    out.append({"context": p["context"], "track_id": tid, "rule_id": rules[0]["id"], "why": "artiste exclu"})
                    flagged[tid] = True
        return out
    monkeypatch.setattr(gen.rules_mod, "verify", fake_verify)
    s = gen.run(FakeJob(), "u1", "2026-12-01", "guided", {"contexts": ["drive"], "discovery": "comfort"})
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
    gen.run(FakeJob(), "u1", "2026-12-01", "guided", {"contexts": ["drive"], "discovery": "comfort"})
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
    s = gen.run(FakeJob(), "u1", "2026-12-01", "guided", {"contexts": ["focus", "drive"], "discovery": "comfort"})
    sid = next(p["spotify_id"] for p in s["playlists"] if p["context"] == "drive")
    items = list(FakeSpotify.playlists[sid]["items"])
    n = len(items)
    fs = FakeSpotify()
    # Pas ici (exclu) : correction durable + remplacement à la même place
    r = edit.remove_from_playlist("u1", sid, items[0], "here_excluded", sp=fs)
    new = FakeSpotify.playlists[sid]["items"]
    assert r["replacement"] and new[0] == r["replacement"] and items[0] not in new and len(new) == n
    ov = db.fetchone("SELECT value FROM feature_overrides WHERE track_id = ? AND feature = 'ctx:drive'", (items[0],))
    assert jloads(ov["value"]) == 0
    # Plus jamais : statut « Pas pour moi »
    edit.remove_from_playlist("u1", sid, items[1], "never", sp=fs)
    assert db.fetchone("SELECT status FROM priorities WHERE item_id = ?", (items[1],))["status"] == "avoid"
    # Pas aujourd'hui : rien d'appris, mais pas de retour le même jour, même en régénérant
    edit.remove_from_playlist("u1", sid, items[2], "today", sp=fs)
    assert not db.fetchone("SELECT 1 AS x FROM feature_overrides WHERE track_id = ?", (items[2],))
    gen.run(FakeJob(), "u1", "2026-12-01", "again")
    for p in FakeSpotify.playlists.values():
        assert not {items[0], items[1], items[2]} & set(p["items"]) or p is None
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
