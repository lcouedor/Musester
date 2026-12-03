"""Emplacements (« slots ») Spotify fixes, à la place de la suppression des
anciennes playlists.

L'app possède un nombre fixe de playlists Spotify (`params["slots"]`, au
moins `max_playlists`), enregistrées dans `managed_playlists`. Chaque jour,
celles dont on a besoin sont renommées et remplies (« Travail calme — 03/12 »),
les autres sont vidées et renommées « Musester · libre ». Bibliothèque
Spotify propre, playlists toujours au même endroit, téléchargement hors
ligne conservé quand le contenu change.

Propriété établie uniquement par la base : le nom Spotify n'est jamais une
preuve. Fonction pure, testable sans Spotify.
"""

FREE_NAME = "Musester · libre"
FREE_DESC = "Emplacement Musester libre — rempli à la prochaine génération."


def assign_slots(slots: list, contexts: list, today: str, n_slots: int, full: bool = True) -> dict:
    """slots : [{spotify_id, day, context, status ('active'|'free'), updated_at}]
    (playlists gérées encore présentes). contexts : contextes à remplir.
    full : génération complète (sinon régénération d'une seule playlist :
    les autres emplacements ne bougent pas).

    → {"assign": {contexte: spotify_id | None (à créer)},
       "free": [spotify_id à vider], "extra": [spotify_id à supprimer]}
    Ordre de préférence pour un contexte :
    1. l'emplacement qui porte déjà ce contexte aujourd'hui (régénération) ;
    2. celui qui l'a porté le plus récemment (même place qu'hier) ;
    3. un emplacement libre, puis le moins récemment utilisé ;
    4. sinon un nouvel emplacement (tant qu'on reste sous n_slots).
    """
    live = sorted((s for s in slots if s["status"] in ("active", "free")),
                  key=lambda s: (s["day"] == today, s.get("updated_at") or ""), reverse=True)
    # Au-delà de la capacité (anciennes playlists d'avant les slots) : à
    # supprimer, en gardant toujours celles d'aujourd'hui.
    keep, extra = [], []
    for s in live:
        (keep if len(keep) < n_slots or s["day"] == today else extra).append(s)
    taken, assign = set(), {}

    def pick(pred, key=None):
        cand = [s for s in keep if s["spotify_id"] not in taken and pred(s)]
        if key:
            cand.sort(key=key)
        return cand[0] if cand else None

    # 1re passe : chaque contexte retrouve son emplacement (aujourd'hui, ou le
    # plus récent qui l'a porté) ; 2e passe : les nouveaux prennent le reste.
    for ctx in contexts:
        s = (pick(lambda s: s["day"] == today and s["context"] == ctx and s["status"] == "active")
             or pick(lambda s: s["context"] == ctx and s["day"] != today,
                     key=lambda s: "~" if not s.get("day") else _neg(s["day"])))
        if s:
            taken.add(s["spotify_id"])
            assign[ctx] = s["spotify_id"]
    for ctx in contexts:
        if ctx in assign:
            continue
        s = (pick(lambda s: s["status"] == "free" or s["day"] != today,
                  key=lambda s: (s["status"] != "free", s.get("updated_at") or ""))
             or (pick(lambda s: s["context"] not in contexts) if full else None))
        assign[ctx] = s["spotify_id"] if s else None
        if s:
            taken.add(s["spotify_id"])
    assign = {c: assign[c] for c in contexts}
    free = []
    if full:
        free = [s["spotify_id"] for s in keep if s["spotify_id"] not in taken and s["status"] == "active"]
    return {"assign": assign, "free": free, "extra": [s["spotify_id"] for s in extra]}


def _neg(day: str) -> str:
    """Tri décroissant d'une date ISO avec un tri croissant."""
    return "".join(chr(255 - ord(c)) for c in day)
