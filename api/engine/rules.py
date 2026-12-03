"""Règles personnelles (« jamais de rap au travail », « 2 titres max par
artiste »…), écrites en français par l'utilisateur, traduites UNE fois par
l'IA en contraintes structurées (daily/rules.py), appliquées ici de façon
déterministe. Ce que la structure ne sait pas exprimer est rattrapé par la
vérification IA après composition.

Forme d'une règle compilée :
  kind      exclude | only | prefer | limit | other
  contexts  [] = toutes les playlists, sinon la liste des contextes visés
  families, artists, moods, vocals, languages : critères (OU à l'intérieur
            d'un critère, ET entre critères ; vide = pas de contrainte)
  energy_min / energy_max : 0 = pas de contrainte
  max_per_artist : 0 = pas de contrainte (kind = limit)
"""
import re
import unicodedata


def _n(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def applies(rule: dict, ctx: str) -> bool:
    cs = rule.get("contexts") or []
    return not cs or ctx in cs


def has_criteria(rule: dict) -> bool:
    return any(rule.get(k) for k in ("families", "artists", "moods", "vocals", "languages",
                                     "energy_min", "energy_max"))


def matches(t: dict, rule: dict) -> bool:
    """Le morceau correspond-il aux critères de la règle ? (ET entre critères)"""
    f = t.get("f") or {}
    fams = rule.get("families") or []
    if fams and f.get("family") not in fams and f.get("family2") not in fams:
        return False
    arts = {_n(a) for a in rule.get("artists") or []}
    if arts and not arts & {_n(a) for a in t.get("artist_names") or []}:
        return False
    moods = rule.get("moods") or []
    if moods and not set(moods) & set(f.get("moods") or []):
        return False
    vox = rule.get("vocals") or []
    if vox and f.get("vocals") not in vox:
        return False
    langs = rule.get("languages") or []
    if langs:
        if f.get("vocals") == "instrumental" or t.get("lang") not in langs:
            return False
    e = f.get("energy") or 3
    if rule.get("energy_min") and e < rule["energy_min"]:
        return False
    if rule.get("energy_max") and e > rule["energy_max"]:
        return False
    return True


def blocks(t: dict, ctx: str, rules: list) -> bool:
    for r in rules or []:
        if not applies(r, ctx) or not has_criteria(r):
            continue
        if r.get("kind") == "exclude" and matches(t, r):
            return True
        if r.get("kind") == "only" and not matches(t, r):
            return True
    return False


def bonus(t: dict, ctx: str, rules: list) -> float:
    b = 0.0
    for r in rules or []:
        if r.get("kind") == "prefer" and applies(r, ctx) and has_criteria(r) and matches(t, r):
            b += 0.5
    return b


def preferred_families(ctx: str, rules: list) -> set:
    out = set()
    for r in rules or []:
        if r.get("kind") in ("prefer", "only") and applies(r, ctx):
            out.update(r.get("families") or [])
    return out


def artist_cap(ctx: str, rules: list):
    caps = [r["max_per_artist"] for r in rules or []
            if r.get("kind") == "limit" and applies(r, ctx) and r.get("max_per_artist")]
    return min(caps) if caps else None
