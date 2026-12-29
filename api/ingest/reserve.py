"""Réserve de découvertes par scène (5.61).

La réserve, ce sont les découvertes jamais encore proposées. Elle grossissait
d'une centaine de titres par jour, bien plus vite que ce que tu écoutes. On
ne cherche donc plus de nouveaux titres pour une scène qui en a déjà assez en
réserve (`SCENE_TARGET`), ni du tout au-delà de `TOTAL_CAP`. Une scène peu
fournie (la tienne quand tu t'y mets, ou celle d'un nouvel utilisateur) est
explorée jusqu'à atteindre le seuil.

Ne limite que la recherche de fond (exploration de la nuit, découverte
quotidienne). Ce que tu demandes toi-même (une playlist sur un thème, depuis
un titre, tes albums enregistrés, tes artistes à explorer) cherche toujours
ce qu'il faut.

La scène d'un titre est celle de son sous-genre (`subgenre_scenes`) ; celle
d'un artiste, la plus fréquente parmi ses titres classés.
"""
from collections import Counter

from db import fetchall
from util import jloads, norm

SCENE_TARGET = 80
TOTAL_CAP = 4000  # garde-fou : la limite utile est celle de chaque scène


def _subgenre_scenes() -> dict:
    return {r["subgenre"]: r["scene"] for r in fetchall("SELECT subgenre, scene FROM subgenre_scenes")}


def _scene(data, smap: dict):
    sg = ((jloads(data) or {}).get("subgenre") or "").strip().lower()
    return smap.get(sg)


def artist_scenes(smap: dict = None) -> dict:
    """{nom d'artiste normalisé : scène la plus fréquente de ses titres}."""
    smap = smap if smap is not None else _subgenre_scenes()
    per = {}
    for r in fetchall("""SELECT t.artist_names, a.data FROM tracks t JOIN track_ai a ON a.track_id = t.id"""):
        names = jloads(r["artist_names"], [])
        sc = _scene(r["data"], smap)
        if names and sc:
            per.setdefault(norm(names[0]), Counter())[sc] += 1
    return {a: c.most_common(1)[0][0] for a, c in per.items()}


class Reserve:
    """État de la réserve d'un utilisateur : titres jamais proposés par scène."""

    def __init__(self, user_id: str):
        self.smap = _subgenre_scenes()
        self.artists = artist_scenes(self.smap)
        self.by_scene = Counter()
        self.total = 0
        for r in fetchall("""SELECT t.artist_names, a.data FROM discovery d
                             JOIN tracks t ON t.id = d.track_id
                             LEFT JOIN track_ai a ON a.track_id = d.track_id
                             WHERE d.user_id = ? AND d.status = 'active'
                             AND NOT EXISTS (SELECT 1 FROM proposals p WHERE p.user_id = d.user_id
                                             AND p.track_id = d.track_id)""", (user_id,)):
            self.total += 1
            sc = _scene(r["data"], self.smap) if r["data"] else None
            if not sc:
                names = jloads(r["artist_names"], [])
                sc = self.artists.get(norm(names[0])) if names else None
            if sc:
                self.by_scene[sc] += 1
        # Candidats de la nuit pas encore repris : comptés dans la scène de
        # l'artiste d'où ils viennent
        for r in fetchall("""SELECT anchor, COUNT(*) AS n FROM crawl_candidates WHERE user_id = ?
                             AND status = 'new' GROUP BY anchor""", (user_id,)):
            self.total += r["n"]
            sc = self.artists.get(norm(r["anchor"]))
            if sc:
                self.by_scene[sc] += r["n"]

    @property
    def full(self) -> bool:
        return self.total >= TOTAL_CAP

    def scene_full(self, scene) -> bool:
        return bool(scene) and self.by_scene.get(scene, 0) >= SCENE_TARGET

    def artist_ok(self, name: str) -> bool:
        """Chercher autour de cet artiste sert encore à quelque chose (scène
        inconnue : oui)."""
        return not self.full and not self.scene_full(self.artists.get(norm(name)))

    def subgenre_ok(self, subgenre: str) -> bool:
        return not self.full and not self.scene_full(self.smap.get((subgenre or "").strip().lower()))
