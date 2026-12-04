"""Analyse audio : correspondance des mesures, fusion avec l'IA, désaccords."""
from engine import audio as AU
from engine.data import resolve_features
from engine.fit import sound_mean, sound_sim
from engine.params import merged

PIANO = {"instrumental": 0.98, "danceable": 0.05, "happy": 0.1, "sad": 0.6, "aggressive": 0.0, "relaxed": 0.99,
         "arousal": 3.1, "valence": 3.5, "bpm": 70}
METAL = {"instrumental": 0.81, "danceable": 0.01, "happy": 0.02, "sad": 0.01, "aggressive": 1.0, "relaxed": 0.0,
         "arousal": 5.6, "valence": 6.0, "bpm": 105}
DISCO = {"instrumental": 0.1, "danceable": 0.99, "happy": 0.8, "sad": 0.05, "aggressive": 0.02, "relaxed": 0.1,
         "arousal": 6.9, "valence": 6.1, "bpm": 104}
AI = {"family": "pop", "energy": 4, "vocals": "vocal", "danceability": 4, "tempo": "mid", "known": True,
      "confidence": "high", "contexts": {}, "moods": []}


def test_derive_scales():
    p, m, d = AU.derive(PIANO), AU.derive(METAL), AU.derive(DISCO)
    assert p["energy"] == 1 and p["vocals"] == "instrumental" and p["danceability"] == 1 and p["tempo"] == "slow"
    assert m["energy"] == 5
    # Solo de guitare saturée : pas pris pour de l'instrumental
    assert m["vocals"] == "sparse"
    assert d["energy"] >= 4 and d["danceability"] >= 3 and d["vocals"] == "vocal"
    assert AU.derive({}) == {}


def test_fusion_audio_wins_only_when_ai_doubts():
    params = merged()
    audio = {"a": AU.derive(PIANO)}
    f, meta = resolve_features(AI, {}, params, audio, None)
    # Désaccord net sur un titre que l'IA connaît : la moyenne des deux
    assert f["energy"] == 3 and meta["energy"]["source"] == "audio" and meta["energy"]["audio_value"] == 1
    unknown = {**AI, "known": False, "confidence": "low"}
    f, meta = resolve_features(unknown, {}, params, audio, None)
    assert f["energy"] == 1 and f["vocals"] == "instrumental" and meta["energy"]["source"] == "audio"
    assert f["family"] == "pop"  # le genre reste à l'IA
    assert f["_confidence"] >= params["audio"]["unknown_floor"]
    # Ta correction passe avant l'audio
    ov = {"energy": {"value": 3, "source": "human", "confidence": 0.9}}
    f, meta = resolve_features(unknown, ov, params, audio, None)
    assert f["energy"] == 3 and meta["energy"]["source"] == "human"
    # Audio coupé dans les réglages → IA seule
    off = merged({"audio": {"use": 0}})
    f, _ = resolve_features(unknown, {}, off, audio, None)
    assert f["energy"] == 4
    # Sans analyse : IA seule, rien d'écarté
    f, _ = resolve_features(unknown, {}, params, None, None)
    assert f["energy"] == 4 and "_audio" not in f


def test_calibrated_winner_applies_to_known_tracks():
    params = merged()
    audio = {"a": AU.derive(PIANO)}
    calib = {"features": {"energy": {"winner": "audio", "audio": 0.83}, "vocals": {"winner": "ai"}}}
    f, meta = resolve_features(AI, {}, params, audio, calib)
    assert f["energy"] == 3  # énergie : la moyenne, même avec un gagnant
    assert f["vocals"] == "vocal"


def test_disagreements():
    a = AU.derive(PIANO)
    d = {k: (ai, au) for k, ai, au, _ in AU.disagreements(AI, a)}
    assert d["energy"] == (4, 1) and d["vocals"] == ("vocal", "instrumental") and d["danceability"] == (4, 1)
    close = {**AI, "energy": 2, "vocals": "sparse", "danceability": 2}
    assert AU.disagreements(close, a) == []


def test_embedding_similarity_blends_with_features():
    import math
    v = (0.5,) * 8
    e1 = tuple([1.0] + [0.0] * 63)
    e2 = tuple([0.0, 1.0] + [0.0] * 62)
    c = sound_mean([(v, e1)])
    assert math.isclose(sound_sim((v, e1), c), 1.0)
    assert sound_sim((v, e2), c) < sound_sim((v, e1), c)
    # Titre sans empreinte : seulement les caractéristiques
    assert math.isclose(sound_sim((v, None), c), 1.0)
    assert sound_mean([]) is None


def test_preview_link_freshness():
    import time
    from daily import arbitrate as A
    assert not A._fresh(f"https://x/p.mp3?hdnea=exp={int(time.time()) - 60}~acl=x")
    assert A._fresh(f"https://x/p.mp3?hdnea=exp={int(time.time()) + 900}~acl=x")
    assert A._fresh("https://audio-ssl.itunes.apple.com/p.m4a")
