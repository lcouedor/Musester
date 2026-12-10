"""Tests du moteur, indépendants de Spotify et de l'IA (brief §20.9)."""
import os
import random
from datetime import datetime, timezone, timedelta

os.environ.setdefault("MUSESTER_TESTING", "1")

from engine.compose import compose_day, resolve_priority
from engine.params import merged
from engine.slots import assign_slots
from engine.waves import detect
from engine.vocab import family_similarity

NOW = datetime(2026, 12, 2, 12, tzinfo=timezone.utc)

PROFILES = {
    # famille, énergie, valence, lourdeur, tempo, voix, paroles, danse, contextes IA
    "score":  ("film score", 2, 3, 1, "slow", "instrumental", 0, 1, dict(focus=3, chill=3, drive=1, workout=0, social=1, party=0, commute=2, morning=1)),
    "metal":  ("metal", 5, 2, 5, "fast", "vocal", 1, 3, dict(focus=0, chill=0, drive=3, workout=3, social=0, party=1, commute=2, morning=0)),
    "rock":   ("rock", 4, 3, 3, "fast", "vocal", 1, 3, dict(focus=0, chill=0, drive=3, workout=3, social=1, party=2, commute=3, morning=2)),
    "lofi":   ("lo-fi/chill beats", 2, 3, 1, "mid", "instrumental", 0, 2, dict(focus=3, chill=3, drive=1, workout=0, social=2, party=0, commute=2, morning=2)),
    "pop":    ("pop", 3, 4, 1, "mid", "vocal", 1, 4, dict(focus=0, chill=1, drive=3, workout=2, social=3, party=3, commute=3, morning=3)),
    "chanson": ("chanson française", 2, 3, 1, "mid", "vocal", 2, 2, dict(focus=0, chill=2, drive=2, workout=0, social=2, party=0, commute=2, morning=2)),
}


def feat(kind):
    fam, e, v, h, tempo, vox, lyr, dance, ctx = PROFILES[kind]
    return {"family": fam, "family2": "none", "energy": e, "valence": v, "heaviness": h, "tempo": tempo,
            "vocals": vox, "lyrics_focus": lyr, "danceability": dance, "texture": "mixed",
            "moods": [], "contexts": dict(ctx), "_confidence": 0.75, "known": True}


def make_catalog(spec, seed=1):
    """spec: [(kind, n_tracks, n_artists, liked)]"""
    rng = random.Random(seed)
    tracks, known = {}, set()
    for kind, n, n_art, liked in spec:
        for i in range(n):
            aid = f"{kind}_a{i % n_art}"
            tid = f"{kind}_{'l' if liked else 'd'}{i}"
            days = rng.randint(1, 700)
            tracks[tid] = {
                "id": tid, "name": tid, "artist_ids": [aid], "artist_names": [aid],
                "album_id": f"{aid}_alb", "duration_ms": 210000, "f": feat(kind),
                "liked": liked, "liked_days": days,
                "plays_decay": rng.random() * 3 if liked else 0, "top_track": 0,
                "last_play_days": rng.choice([None, 3, 40, 200]) if liked else None,
            }
            if liked:
                known.add(aid)
            else:
                tracks[tid]["disc"] = {"quality": 0.6}
    liked = [(t, (NOW - timedelta(days=x["liked_days"])).isoformat()) for t, x in tracks.items() if x["liked"]]
    params = merged()
    waves, tw = detect(liked, params, NOW)
    return {"tracks": tracks, "artist_aff": {}, "known_artists": known, "priorities": {},
            "track_wave": tw, "wave_weight": {w["id"]: w["weight"] for w in waves}, "labels": {}}


BASE = [("score", 40, 6, True), ("metal", 40, 8, True), ("rock", 40, 10, True),
        ("lofi", 40, 8, True), ("pop", 40, 10, True), ("chanson", 30, 6, True),
        ("rock", 40, 15, False), ("pop", 30, 15, False), ("score", 20, 8, False)]


def add_time(cat):
    cat["tracks"]["time"] = {
        "id": "time", "name": "Time", "artist_ids": ["zimmer"], "artist_names": ["Hans Zimmer"],
        "album_id": "inception", "duration_ms": 275000, "f": feat("score"), "liked": True,
        "liked_days": 900, "plays_decay": 0, "top_track": 0,
    }
    cat["known_artists"].add("zimmer")


def by_ctx(res):
    return {r["context"]: r for r in res}


def test_must_have_only_in_compatible_playlist():
    cat = make_catalog(BASE)
    add_time(cat)
    cat["priorities"][("track", "time")] = "must"
    p = merged()
    # Journée rock/sport uniquement : Time ne doit apparaître nulle part
    res = compose_day(cat, {"contexts": ["workout"], "discovery": 0.4}, p, seed=3)
    assert all("time" not in r["tracks"] for r in res)
    assert res[0]["unplaced_musts"] and res[0]["unplaced_musts"][0]["id"] == "time"
    # Journée avec travail : Time garanti dans le travail, pas dans le sport
    for seed in range(8):
        cat = make_catalog(BASE, seed)
        add_time(cat)
        cat["priorities"][("track", "time")] = "must"
        r = by_ctx(compose_day(cat, {"contexts": ["focus", "workout"], "discovery": 0.4}, p, seed=seed))
        assert "time" in r["focus"]["tracks"]
        assert "time" not in r["workout"]["tracks"]


def test_avoid_and_conflict_rules():
    t = {"id": "x", "album_id": "al", "artist_ids": ["a1", "a2"]}
    assert resolve_priority(t, {("artist", "a1"): "must", ("track", "x"): "avoid"})[0] == "avoid"
    assert resolve_priority(t, {("artist", "a1"): "avoid", ("track", "x"): "favorite"})[0] == "favorite"
    assert resolve_priority(t, {("artist", "a1"): "avoid", ("album", "al"): "deepen"})[0] == "deepen"
    # « à éviter » sur un artiste invité n'exclut pas le morceau
    assert resolve_priority(t, {("artist", "a2"): "avoid"})[0] == "normal"
    assert resolve_priority(t, {("artist", "a1"): "avoid"})[0] == "avoid"

    cat = make_catalog(BASE)
    cat["priorities"][("artist", "rock_a0")] = "avoid"
    res = compose_day(cat, {"contexts": ["drive", "workout"], "discovery": 0.4}, merged(), seed=1)
    for r in res:
        assert not any("rock_a0" in cat["tracks"][t]["artist_ids"] for t in r["tracks"])


def test_context_coherence():
    cat = make_catalog(BASE)
    res = by_ctx(compose_day(cat, {"contexts": ["focus", "workout", "chill"], "discovery": 0.4}, merged(), seed=2))
    fams = lambda ctx: {cat["tracks"][t]["f"]["family"] for t in res[ctx]["tracks"]}
    assert "metal" not in fams("focus") and "metal" not in fams("chill")
    assert "film score" not in fams("workout") and "lo-fi/chill beats" not in fams("workout")


def test_duration_and_short_warning():
    cat = make_catalog(BASE)
    res = compose_day(cat, {"contexts": ["drive"], "discovery": 0.4}, merged(), seed=1)
    assert res[0]["duration_ms"] >= 45 * 60000
    assert not res[0]["warnings"]
    small = make_catalog([("score", 6, 3, True), ("metal", 60, 10, True)])
    res = compose_day(small, {"contexts": ["focus"], "discovery": 0.4}, merged(), seed=1)
    assert res[0]["duration_ms"] < 45 * 60000
    assert res[0]["warnings"]
    assert all(small["tracks"][t]["f"]["family"] == "film score" for t in res[0]["tracks"])


def test_artist_diversity_cap():
    cat = make_catalog([("rock", 80, 3, True), ("rock", 40, 20, True)])
    res = compose_day(cat, {"contexts": ["drive"], "discovery": 0.2}, merged(), seed=1)
    counts = {}
    for t in res[0]["tracks"]:
        a = cat["tracks"][t]["artist_ids"][0]
        counts[a] = counts.get(a, 0) + 1
    assert max(counts.values()) <= 4


def test_discovery_dial_changes_mix():
    def new_share(d):
        tot = new = 0
        for s in range(5):
            cat = make_catalog(BASE, s)
            r = compose_day(cat, {"contexts": ["drive"], "discovery": d}, merged(), seed=s)[0]
            tot += len(r["tracks"])
            new += sum(1 for t in r["tracks"] if not cat["tracks"][t]["liked"])
        return new / tot
    assert new_share(0.9) > new_share(0.1) + 0.15


def test_duplicates_across_day_limited_when_discovering():
    cat = make_catalog(BASE)
    res = compose_day(cat, {"contexts": ["drive", "morning"], "discovery": 0.8}, merged(), seed=4)
    a, b = set(res[0]["tracks"]), set(res[1]["tracks"])
    assert len(a & b) <= 0.25 * min(len(a), len(b))


def test_regeneration_varies():
    cat = make_catalog(BASE)
    a = compose_day(cat, {"contexts": ["drive"], "discovery": 0.4}, merged(), seed=1)[0]["tracks"]
    cat = make_catalog(BASE)
    b = compose_day(cat, {"contexts": ["drive"], "discovery": 0.4}, merged(), seed=2)[0]["tracks"]
    assert set(a) != set(b)


def test_redo_renews_previous_version():
    """« Refaire » (5.25) : les titres de la version précédente reculent."""
    intent = {"contexts": ["drive"], "discovery": 0.4}
    spec = [("rock", 45, 15, True), ("rock", 15, 8, False)]  # peu de titres : sans recul, ~2/3 identiques
    a = compose_day(make_catalog(spec), intent, merged(), seed=1)[0]["tracks"]
    same = compose_day(make_catalog(spec), intent, merged(), seed=2)[0]["tracks"]
    redo = compose_day(make_catalog(spec), intent, merged(), seed=2, previous={"drive": set(a)})[0]["tracks"]
    assert len(set(same) & set(a)) >= len(a) / 2
    assert len(set(redo) & set(a)) <= len(a) / 4


def test_waves_grouping_and_decay():
    p = merged()
    likes = [("a", "2026-01-02T10:00:00Z"), ("b", "2026-01-02T11:00:00Z"), ("c", "2026-01-02T20:00:00Z"),
             ("d", "2026-01-02T21:00:00Z"), ("e", "2026-01-03T09:00:00Z"), ("f", "2026-01-03T10:00:00Z"),
             ("g", "2026-01-03T12:00:00Z"), ("h", "2025-12-03T10:00:00Z"), ("i", "2025-12-03T18:00:00Z")]
    waves, tw = detect(likes, p, datetime(2026, 1, 10, tzinfo=timezone.utc))
    assert len(waves) == 2
    assert tw["a"] == tw["g"] != tw["h"]
    assert waves[0]["size"] == 7 and waves[1]["size"] == 2
    assert waves[0]["weight"] > waves[1]["weight"] > p["waves"]["floor"]
    # Une vague très ancienne garde une importance résiduelle
    old, _ = detect([("z", "2020-01-01T00:00:00Z")], p, NOW)
    assert old[0]["weight"] >= p["waves"]["floor"]
    # Taille ≠ importance : une grosse vague ancienne pèse moins qu'une petite récente
    big_old = [(f"o{i}", "2026-06-01T10:00:00Z") for i in range(30)]
    small_new = [("n1", "2026-11-28T10:00:00Z")]
    w, tw = detect(big_old + small_new, p, NOW)
    weights = {x["id"]: x["weight"] for x in w}
    assert weights[tw["n1"]] > weights[tw["o0"]]


def test_waves_do_not_merge_forever():
    p = merged()
    likes = [(f"t{i}", (datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=2 * i)).isoformat()) for i in range(40)]
    waves, _ = detect(likes, p, NOW)
    assert len(waves) >= 3


def _slot(sid, day, ctx, status="active", at=None):
    return {"spotify_id": sid, "day": day, "context": ctx, "status": status, "updated_at": at or day + "T08:00:00Z"}


def test_slots_reuse_same_place_for_same_context():
    slots = [_slot("A", "2026-12-01", "focus"), _slot("B", "2026-12-01", "drive"), _slot("C", "2026-11-30", "chill")]
    r = assign_slots(slots, ["drive", "focus"], "2026-12-02", 5)
    assert r["assign"] == {"drive": "B", "focus": "A"}
    assert r["free"] == ["C"] and r["extra"] == []


def test_slots_new_contexts_take_free_slots_then_create():
    slots = [_slot("A", "2026-12-01", "focus"), _slot("F", "2026-11-28", "", "free")]
    r = assign_slots(slots, ["workout", "party", "focus"], "2026-12-02", 5)
    assert r["assign"]["focus"] == "A" and r["assign"]["workout"] == "F" and r["assign"]["party"] is None


def test_slots_regenerate_one_keeps_others():
    slots = [_slot("A", "2026-12-02", "focus"), _slot("B", "2026-12-02", "drive")]
    r = assign_slots(slots, ["drive"], "2026-12-02", 5, full=False)
    assert r == {"assign": {"drive": "B"}, "free": [], "extra": []}
    # Génération complète le même jour avec d'autres réponses : l'emplacement
    # de focus, plus utile, est repris par workout (rien à créer)
    r = assign_slots(slots, ["drive", "workout"], "2026-12-02", 5)
    assert r["assign"] == {"drive": "B", "workout": "A"} and r["free"] == []
    r = assign_slots(slots, ["drive"], "2026-12-02", 5)
    assert r["free"] == ["A"]


def test_slots_old_daily_playlists_beyond_capacity_are_removed_once():
    slots = [_slot(f"d{i}", f"2026-11-{10 + i:02d}", "focus") for i in range(8)]
    r = assign_slots(slots, ["focus"], "2026-12-02", 5)
    assert len(r["extra"]) == 3 and set(r["extra"]) == {"d0", "d1", "d2"}
    assert r["assign"]["focus"] == "d7"  # la plus récente « focus »


def test_similar_contexts_merged():
    cat = make_catalog(BASE)
    res = compose_day(cat, {"contexts": ["drive", "commute"], "discovery": 0.4}, merged(), seed=1)
    assert [r["context"] for r in res] == ["drive"]


def test_no_far_genres_mixed():
    for seed in range(6):
        cat = make_catalog(BASE, seed)
        for r in compose_day(cat, {"contexts": ["drive", "morning", "workout"], "discovery": 0.5}, merged(), seed=seed):
            for t in r["tracks"]:
                assert family_similarity(cat["tracks"][t]["f"]["family"], r["theme"]) >= 0.4, (r["theme"], t)


def test_day_themes_differ():
    for seed in range(6):
        cat = make_catalog(BASE, seed)
        res = compose_day(cat, {"contexts": ["drive", "morning"], "discovery": 0.4}, merged(), seed=seed)
        assert res[0]["theme"] != res[1]["theme"]


def test_theme_follows_recent_listening():
    # Beaucoup de pop ancienne, un peu de rock liké très récemment
    cat = make_catalog([("pop", 80, 15, True), ("rock", 30, 8, True)])
    for t in cat["tracks"].values():
        if t["f"]["family"] == "rock":
            t["liked_days"] = 2
    liked = [(tid, (NOW - timedelta(days=x["liked_days"])).isoformat()) for tid, x in cat["tracks"].items()]
    waves, tw = detect(liked, merged(), NOW)
    cat["track_wave"], cat["wave_weight"] = tw, {w["id"]: w["weight"] for w in waves}
    for t in cat["tracks"].values():
        if t["f"]["family"] == "rock":
            t["plays_decay"] = 4
        else:
            t["plays_decay"] = 0.1
    res = compose_day(cat, {"contexts": ["drive"], "discovery": 0.2}, merged(), seed=1)
    assert res[0]["theme"] == "rock"


def test_reasons_are_words():
    cat = make_catalog(BASE)
    r = compose_day(cat, {"contexts": ["drive"], "discovery": 0.6}, merged(), seed=1)[0]
    for tid in r["tracks"]:
        why = r["explain"][tid]["why"]
        assert why and all(isinstance(w, str) and not any(ch.isdigit() for ch in w) for w in why)


# ------------------------------------------------------------------ 5.2
def test_rule_excludes_family_in_context():
    cat = make_catalog(BASE)
    rule = {"kind": "exclude", "contexts": ["drive"], "families": ["metal"], "artists": [], "moods": [],
            "vocals": [], "languages": [], "energy_min": 0, "energy_max": 0, "max_per_artist": 0}
    res = by_ctx(compose_day(cat, {"contexts": ["drive", "workout"], "discovery": 0.3, "rules": [rule]},
                             merged(), seed=3))
    assert all(cat["tracks"][t]["f"]["family"] != "metal" for t in res["drive"]["tracks"])


def test_rule_artist_limit():
    cat = make_catalog(BASE)
    rule = {"kind": "limit", "contexts": [], "families": [], "artists": [], "moods": [], "vocals": [],
            "languages": [], "energy_min": 0, "energy_max": 0, "max_per_artist": 1}
    for r in compose_day(cat, {"contexts": ["drive"], "discovery": 0.3, "rules": [rule]}, merged(), seed=2):
        arts = [cat["tracks"][t]["artist_ids"][0] for t in r["tracks"]]
        assert len(arts) == len(set(arts))


def test_banned_tracks_never_come_back():
    cat = make_catalog(BASE)
    first = compose_day(cat, {"contexts": ["drive"], "discovery": 0.3}, merged(), seed=5)[0]
    ban = set(first["tracks"][:5])
    again = compose_day(cat, {"contexts": ["drive"], "discovery": 0.3}, merged(), seed=5, banned={"drive": ban})[0]
    assert not ban & set(again["tracks"])


def test_uncategorized_liked_track_gets_a_chance():
    """Un titre aimé d'un genre rare (inclassable) finit par sortir en joker,
    sans jamais faire entrer de titres de genres courants hors thème."""
    hits = 0
    for seed in range(12):
        cat = make_catalog(BASE, seed)
        f = feat("rock")
        f["family"] = "other"
        cat["tracks"]["misa"] = {"id": "misa", "name": "Misa Misa", "artist_ids": ["corpse"],
                                 "artist_names": ["CORPSE"], "album_id": "x", "duration_ms": 120000, "f": f,
                                 "liked": True, "liked_days": 30, "plays_decay": 2, "top_track": 0}
        for r in compose_day(cat, {"contexts": ["drive", "workout"], "discovery": 0.3}, merged(), seed=seed):
            if "misa" in r["tracks"]:
                hits += 1
                assert r["explain"]["misa"].get("joker")
                assert "Hors des cases" in r["explain"]["misa"]["why"]
    assert hits >= 3


def test_wildcards_can_be_disabled():
    cat = make_catalog(BASE)
    f = feat("rock")
    f["family"] = "other"
    cat["tracks"]["misa"] = {"id": "misa", "name": "Misa", "artist_ids": ["corpse"], "artist_names": ["CORPSE"],
                             "album_id": "x", "duration_ms": 120000, "f": f, "liked": True, "liked_days": 30,
                             "plays_decay": 2, "top_track": 0}
    p = merged({"wildcards_per_hour": 0})
    for seed in range(6):
        for r in compose_day(cat, {"contexts": ["drive", "workout"], "discovery": 0.3}, p, seed=seed):
            assert "misa" not in r["tracks"]


# ------------------------------------------------------------ 5.3 : cohérence
def test_playlist_named_after_its_content():
    from engine.compose import _qualifier
    tracks = {f"r{i}": {"duration_ms": 200000, "f": {"family": "rock", "energy": 4}} for i in range(7)}
    tracks.update({f"h{i}": {"duration_ms": 200000, "f": {"family": "hip-hop/rap", "energy": 4}} for i in range(3)})
    res = {"context": "drive", "theme": "hip-hop/rap", "tracks": list(tracks)}
    assert _qualifier(res, tracks, "auto") == "rock"  # pas « rap » : le contenu est rock
    mixed = {f"x{i}": {"duration_ms": 200000, "f": {"family": fam, "energy": 2}}
             for i, fam in enumerate(["rock", "pop", "jazz", "film score", "hip-hop/rap", "electronic"])}
    assert _qualifier({"context": "drive", "theme": "rock", "tracks": list(mixed)}, mixed, "auto") == "calme"


def test_rare_film_score_never_jokes_into_pop():
    """Hans Zimmer (genre rare chez toi, indispensable) ne s'invite pas dans
    une playlist pop, ni en joker ni en incontournable."""
    cat = make_catalog([("pop", 60, 12, True), ("rock", 50, 10, True)])
    for i in range(8):
        f = feat("pop")  # son proche de la pop : seul le genre les distingue
        f["family"] = "film score"
        cat["tracks"][f"hz{i}"] = {"id": f"hz{i}", "name": f"hz{i}", "artist_ids": ["zimmer"],
                                   "artist_names": ["Hans Zimmer"], "album_id": "ost", "duration_ms": 200000,
                                   "f": f, "liked": True, "liked_days": 20, "plays_decay": 3, "top_track": 0}
    cat["priorities"][("artist", "zimmer")] = "must"
    for seed in range(8):
        for r in compose_day(cat, {"contexts": ["commute", "party"], "discovery": 0.3}, merged(), seed=seed):
            if r["theme"] in ("pop", "rock"):
                assert not any(t.startswith("hz") for t in r["tracks"]), (seed, r["context"])


def test_epic_songs_kept_out_of_focus():
    from engine.fit import context_fit
    f = feat("pop")
    f.update(energy=3, heaviness=1, vocals="sparse", lyrics_focus=0, contexts=dict(focus=2))
    calm = context_fit(f, "focus")[0]
    f["moods"] = ["epic", "triumphant"]
    assert context_fit(f, "focus")[0] < 0.5 <= calm


def test_graded_context_override():
    from engine.fit import context_fit
    f = feat("metal")
    for lvl, lo, hi in ((3, 0.85, 1), (2, 0.65, 0.75), (1, 0.5, 0.6)):
        f["_ctx_forced"] = {"focus": lvl}
        assert lo <= context_fit(f, "focus")[0] <= hi
    f["_ctx_forced"] = {"focus": 0}
    assert context_fit(f, "focus")[0] == 0
    f["_ctx_forced"] = {"focus": True}  # ancien format booléen
    assert context_fit(f, "focus")[0] == 0.9


def test_interludes_rarely_picked_for_drive():
    cat = make_catalog(BASE)
    for t in list(cat["tracks"].values()):
        if t["id"].startswith("rock_l") and int(t["id"][6:]) < 10:
            t["duration_ms"] = 55000  # interlude

    def count(p):
        n = 0
        for seed in range(5):
            r = by_ctx(compose_day(cat, {"contexts": ["drive"], "discovery": 0.2}, p, seed=seed))["drive"]
            n += sum(1 for t in r["tracks"] if cat["tracks"][t]["duration_ms"] < 60000)
        return n
    assert count(merged()) * 2 <= count(merged({"weights": {"length": 0}}))


def test_duration_is_the_goal_not_a_track_count():
    """5.34 : la durée demandée fait foi (avant : 30 titres minimum, une heure
    devenait 1 h 20)."""
    cat = make_catalog(BASE)
    r = by_ctx(compose_day(cat, {"contexts": ["commute"], "discovery": 0.4, "durations": {"drive": 50}},
                           merged(), seed=2))["drive"]
    assert 50 <= r["duration_ms"] / 60000 <= 56 and not r["warnings"]


def test_language_majority_bonus():
    cat = make_catalog([("pop", 80, 20, True)])
    for i, t in enumerate(cat["tracks"].values()):
        t["lang"] = "fr" if i % 4 == 0 else "en"

    def share(p):
        tot = en = 0
        for seed in range(6):
            r = compose_day(cat, {"contexts": ["party"], "discovery": 0.1}, p, seed=seed)[0]
            tot += len(r["tracks"])
            en += sum(1 for t in r["tracks"] if cat["tracks"][t]["lang"] == "en")
        return en / tot
    # Léger bonus : la langue majoritaire gagne un peu de place, sans exclusion
    assert share(merged()) > share(merged({"weights": {"language": 0}})) + 0.02


def test_heard_but_not_liked_is_not_new():
    from engine.compose import category, why
    cat = make_catalog(BASE)
    t = cat["tracks"]["score_d0"]
    t.update(heard=True, plays_n=12)
    assert category(t, cat, merged()) == "heard"
    t["_cat"], t["_prio"] = "heard", ("normal", None)
    assert "Nouvel artiste" not in why(t)


def test_moment_label_uses_short_term_only():
    from engine.compose import why
    t = {"_cat": "familiar", "_prio": ("normal", None), "_comp": {"affinity": 0.2}, "liked": True,
         "top_track": 0.3, "top_short": 0}  # n°1 du top de toujours
    assert "Dans tes titres du moment" not in why(t)
    t["plays_14d"] = 4
    assert "Dans tes titres du moment" in why(t)


# ------------------------------------------------------------ 5.5 : signaux
def _plays(seq, start=1_764_000_000):
    """seq : [(track_id, secondes depuis le début)] → écoutes (played_at = fin)."""
    from datetime import datetime, timezone
    return [{"track_id": t, "played_at": datetime.fromtimestamp(start + s, timezone.utc).isoformat()} for t, s in seq]


def test_partial_listen_detected_from_gaps():
    from engine.signals import analyze
    durs = {"a": 200000, "b": 200000, "c": 200000, "d": 200000}
    # played_at = fin d'écoute : b n'a duré que 40 s ; d suit une longue pause (neutre)
    plays = _plays([("a", 0), ("b", 40), ("c", 240), ("d", 240 + 3 * 3600)])
    sig = analyze(plays, durs)
    assert len(sig["b"]["skips"]) == 1
    assert not sig.get("d", {}).get("skips") and not sig.get("c", {}).get("skips")


def test_skips_from_musester_order_and_loops():
    from engine.signals import analyze
    durs = {t: 180000 for t in "abcdefg"}
    order = list("abcdefg")
    uri = "spotify:playlist:S1"
    plays = [dict(p, context_uri=uri) for p in _plays([("a", 0), ("b", 180), ("e", 360), ("e", 540)])]
    sig = analyze(plays, durs, {"S1": order})
    assert sig["c"]["skips"] and sig["d"]["skips"]  # entre b et e : passés
    assert sig["e"]["loops"] == 1 and sig["a"]["musester"] == 1


def test_imported_reason_end_distinguishes_skip_from_stop():
    from engine.signals import analyze
    durs = {"a": 200000, "b": 200000}
    plays = _plays([("a", 0), ("b", 100)])
    plays[0].update(reason_end="fwdbtn", ms_played=20000, source="export")
    plays[1].update(reason_end="endplay", ms_played=30000, source="export")
    sig = analyze(plays, durs)
    assert len(sig["a"]["skips"]) == 1 and not sig.get("b", {}).get("skips")


def test_fatigue_threshold_and_recovery():
    from engine.signals import fatigue
    calm = fatigue([1, 6, 12], [], 0, tolerance=5)
    tired = fatigue([d / 2 for d in range(30)], [1] * 20, 0, tolerance=5)
    assert calm["penalty"] == 0 and tired["penalty"] > 0.9
    rested = fatigue([d / 2 + 60 for d in range(30)], [61] * 20, 0, tolerance=5)
    assert rested["penalty"] < 0.1  # on arrête d'écouter → la fatigue redescend seule
    fav = fatigue([d for d in range(8)], [], 0, tolerance=9)
    norm = fatigue([d for d in range(8)], [], 0, tolerance=5)
    assert fav["penalty"] < norm["penalty"]  # tolérance plus haute pour un indispensable


def test_lifecycle_phases():
    from engine.signals import phase, fatigue, momentum
    def ph(ages, liked=200):
        f = fatigue(ages, [], 0, 5)
        return phase(ages, liked, f, momentum(ages))
    assert ph([1, 2, 3, 4, 5, 6]) in ("loop", "saturation")
    assert ph([120, 130, 140, 150]) == "dormant"
    assert ph([2, 140, 150, 160]) == "revival"
    assert ph([3], liked=5) == "discovery"


def test_saturated_track_is_set_aside():
    cat = make_catalog(BASE)
    ids = [t for t in cat["tracks"] if t.startswith("score_l")]
    for t in ids[:10]:
        cat["tracks"][t].update(fatigue=1.0, plays_decay=6)  # écouté jusqu'à saturation
    picked = 0
    for seed in range(4):
        r = by_ctx(compose_day(cat, {"contexts": ["focus"], "discovery": 0.2}, merged(), seed=seed))["focus"]
        picked += sum(1 for t in r["tracks"] if t in ids[:10])
    assert picked <= 4


def test_playlist_reach_counts_only_reached_positions():
    from engine.signals import playlist_reach
    props = [{"playlist_id": "S", "day": "2026-12-01", "track_id": f"t{i}", "position": i,
              "proposed_at": "2026-12-01T07:00:00Z"} for i in range(10)]
    plays = [{"track_id": t, "played_at": f"2026-12-01T{8 + i:02d}:00:00Z", "context_uri": "spotify:playlist:S"}
             for i, t in enumerate(["t0", "t1", "t3"])]
    r = playlist_reach(props, plays)[("S", "2026-12-01")]
    assert r["reached"] == 3 and r["heard"] == {"t0", "t1", "t3"}


# ------------------------------------------------- moment de la journée (5.7)
def test_deepen_is_distilled_a_few_per_day():
    cat = make_catalog(BASE)
    # Tout le rock découvert appartient à un artiste « à explorer »
    for t in cat["tracks"].values():
        if t["id"].startswith("rock_d"):
            t["artist_ids"] = ["explo"]
    cat["priorities"][("artist", "explo")] = "deepen"
    p = merged({"artist": {"per_hour": 20}})
    res = compose_day(cat, {"contexts": ["drive", "workout"], "discovery": 0.9}, p, seed=5)
    n = sum(1 for r in res for t in r["tracks"] if t.startswith("rock_d"))
    assert 1 <= n <= p["deepen_per_day"]


def test_unplaced_must_not_reported_when_picked_anyway():
    # Placement garanti impossible (seuil inatteignable) : si la sélection
    # normale prend quand même Time, il ne doit pas être signalé absent
    p = merged()
    p["must_fit_threshold"] = 9
    seen = 0
    for seed in range(8):
        cat = make_catalog(BASE, seed)
        add_time(cat)
        cat["priorities"][("track", "time")] = "must"
        res = compose_day(cat, {"contexts": ["focus"], "discovery": 0.4}, p, seed=seed)
        placed = any("time" in r["tracks"] for r in res)
        seen += placed
        assert bool(res[0]["unplaced_musts"]) == (not placed)
    assert seen  # le cas se produit bien


def test_free_text_keywords_negations_and_moods():
    """5.34 : « pas de paroles » = sans paroles, une négation inverse le sens,
    les humeurs dites en mots sont gardées."""
    from daily.questions import _keywords as k
    assert k("calme pour bosser, pas de paroles", {})["vocals"] == "instrumental"
    assert k("rock pas trop doux", {}) == {"calm": False, "energy_shift": 0}
    assert k("pas calme du tout", {})["energy_shift"] == 1
    assert k("rien que du doux", {})["calm"] is True
    assert "melancholic" in k("soirée pluvieuse", {})["moods"]
    assert k("que des tubes pour faire danser", {})["dance"] is True


def test_duration_comes_before_the_discovery_share():
    """5.47 : « surtout les tiens » mais trop peu de tes titres dans ce style :
    des découvertes du même style complètent la durée (on le dit), plutôt
    qu'une playlist raccourcie ; le style, lui, tient."""
    cat = make_catalog([("rock", 8, 4, True), ("rock", 40, 15, False), ("pop", 60, 10, True)])
    intent = {"contexts": ["sound1"], "discovery": 0.1, "durations": {"sound1": 60},
              "seeds": {"sound1": {"kind": "track", "id": "rock_l0", "ids": ["rock_l0"], "label": "r"}}}
    r = compose_day(cat, intent, merged(), seed=2)[0]
    assert r["duration_ms"] >= 55 * 60000
    assert all(cat["tracks"][t]["f"]["family"] == "rock" for t in r["tracks"])
    assert sum(1 for t in r["tracks"] if not cat["tracks"][t]["liked"]) >= 5
    assert any("découvertes complètent" in w for w in r["warnings"])


def test_mood_clash_with_the_starting_track():
    from engine.compose import mood_clash
    seed = {"introspective", "dark", "tense"}
    assert mood_clash(["playful", "groovy"], seed) >= 0.8    # rap potache après un rap sombre
    assert mood_clash(["playful", "introspective"], seed) == 0           # un pied de chaque côté : passe
    assert mood_clash(["dark", "aggressive"], seed) == 0
    assert mood_clash(["aggressive"], {"peaceful", "dreamy"}) == 1.0
    assert mood_clash(["festive"], {"festive", "melancholic"}) == 0      # départ lui-même mêlé


def test_an_old_classic_judged_of_the_era_is_kept():
    """5.56 : « années 90 à 2010 » : un classique de 1976 que l'IA juge encore
    très écouté à cette époque n'est plus écarté par sa date de sortie."""
    from engine.compose import note_ok
    t = {"id": "jument", "release_date": "1976-01-01"}
    note = {"era_from": 1990, "era_to": 2010}
    assert not note_ok({"energy": 3}, note, t)
    assert note_ok({"energy": 3}, {**note, "ask_scores": {"jument": 3}}, t)
    assert not note_ok({"energy": 3}, {**note, "ask_scores": {"jument": 1}}, t)


def test_listening_time_is_a_target():
    """Une durée visée par playlist, pas une fourchette (5.58)."""
    from daily.generate import build_intent
    from engine.params import DEFAULTS
    params = DEFAULTS
    sounds = [{"id": "a", "label": "A"}]
    got = {t: build_intent({"sounds": sounds, "time": t}, params)["durations"]["sound1"]
           for t in ("short", "medium", "two", "long", "allday")}
    assert got == {"short": 45, "medium": 90, "two": 120, "long": 180, "allday": 240}


def test_unjudged_tracks_stay_in_play_while_the_request_is_checked():
    """5.58 : pendant les tours de vérification, un titre pas encore jugé
    reste en lice (il sera noté au tour suivant) ; au dernier, il sort.
    Avant, seuls les premiers candidats étaient jamais notés."""
    cat = make_catalog([("rock", 8, 4, True), ("rock", 60, 20, False)])
    scored = {t: 3 for t in list(cat["tracks"])[:30]}
    def run(open_):
        note = {"ask": "x", "ask_scores": dict(scored), **({"ask_open": True} if open_ else {})}
        intent = {"contexts": ["sound1"], "discovery": 0.4, "durations": {"sound1": 60},
                  "seeds": {"sound1": {"kind": "track", "id": "rock_l0", "ids": ["rock_l0"], "label": "r"}},
                  "notes": {"sound1": note}}
        r = compose_day(cat, intent, merged(), seed=2)[0]
        return set(r["tracks"]) | set(r.get("candidates") or [])
    assert run(True) - set(scored)
    assert not (run(False) - set(scored) - {"rock_l0"})


def test_a_must_from_the_starting_tracks_scene_is_placed():
    """5.58 : un indispensable de la scène du titre de départ entre avec le
    seuil ordinaire (« Time » restait dehors à 0.56 de proximité)."""
    from engine import compose as C
    cat = make_catalog([("score", 30, 10, True)])
    cat["priorities"][("track", "score_l5")] = "must"
    plans = {"sound1": {"pre": [], "theme": "film score", "scene": {"score_l5": 0.36}}}
    fits = {"sound1": {"score_l5": 0.56}}
    for t in cat["tracks"].values():
        t["_prio"], t["_base"] = ("normal", None), 0.5
    cat["tracks"]["score_l5"]["_prio"] = ("must", "track")
    rep = C._place_musts(cat, list(cat["tracks"].values()), plans, fits, merged())
    assert plans["sound1"]["pre"] == ["score_l5"] and not rep["_unplaced"]
    plans["sound1"].update(pre=[], scene={})
    C._place_musts(cat, list(cat["tracks"].values()), plans, fits, merged())
    assert plans["sound1"]["pre"] == []


def test_ai_judgement_replaces_mood_tags_and_energy_is_never_asked():
    """5.58 : un titre jugé par l'IA sur la demande n'est plus freiné en plus
    par des étiquettes d'humeur (« planant » → rêveur, paisible) ; et
    l'énergie n'est plus demandée : « plus calme » ne retire aucun titre."""
    from engine.compose import _note_bonus, plan_note
    line = {"id": "line", "f": {"family": "pop", "energy": 3, "vocals": "vocal", "moods": ["melancholic", "epic"]}}
    note = {"moods": ["dreamy", "peaceful"]}
    assert _note_bonus(line, note) < _note_bonus(line, {**note, "ask_scores": {"line": 1}})
    intent = {"energy_shift": -1, "notes": {"sound1": {"calm": True, "energy_max": 2, "energy_shift": -1,
                                                       "vocals": "vocal"}}}
    n = plan_note(intent, "sound1")
    assert not any(k in n for k in ("calm", "energy_max", "energy_shift", "energy_min")) and n["vocals"] == "vocal"
    assert plan_note({"energy_shift": 1}, "sound1") is None


def test_a_soundtrack_featuring_does_not_merge_two_scenes():
    """5.58 : Hans Zimmer crédité avec Lady Gaga sur une bande originale :
    un lien faible (genres différents), pas une même scène ; entre artistes
    du même genre, un featuring relie toujours fort."""
    from engine.scene import build_index, artist_sim
    cat = make_catalog([("score", 6, 1, True), ("pop", 6, 1, True), ("rock", 6, 2, True)])
    T = cat["tracks"]
    T["pop_l0"]["artist_ids"] = ["pop_a0", "score_a0"]
    T["rock_l0"]["artist_ids"] = ["rock_a0", "rock_a1"]
    cat.pop("_scene_idx", None)
    idx = build_index(cat)
    assert artist_sim(idx, "pop_a0", "score_a0") < 0.15
    assert artist_sim(idx, "rock_a0", "rock_a1") >= 0.85
