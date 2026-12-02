"""Règle de rétention des playlists générées (brief §12.2-12.3).

Nettoyage déclenché uniquement au moment d'une génération. Une « salve » =
l'ensemble des playlists actives d'une même journée de génération.

On conserve :
- la salve du jour (elle est remplacée/réutilisée, jamais supprimée ici) ;
- toutes les salves de moins de `retention_days` jours (jour J, J-1, J-2
  pour 3 jours) ;
- quoi qu'il arrive, les `keep_last` salves précédentes les plus récentes —
  après une interruption (rien généré pendant 4 jours), les deux dernières
  salves survivent au lieu d'être toutes supprimées d'un coup.

Tout le reste est supprimé. Seules les playlists présentes en base comme
gérées par l'app sont candidates : le nom affiché dans Spotify n'est jamais
une preuve de propriété.
"""
from datetime import date, timedelta


def playlists_to_delete(active: list, today: str, retention_days: int = 3, keep_last: int = 2) -> list:
    """active: [{'spotify_id', 'day'}] (playlists gérées, statut actif)
    → liste des spotify_id à supprimer."""
    t = date.fromisoformat(today)
    cutoff = (t - timedelta(days=retention_days - 1)).isoformat()
    previous_days = sorted({p["day"] for p in active if p["day"] < today}, reverse=True)
    keep = set(previous_days[:keep_last]) | {d for d in previous_days if d >= cutoff} | {today}
    # Une playlist datée du futur (horloge du téléphone décalée) n'est jamais touchée
    return [p["spotify_id"] for p in active if p["day"] not in keep and p["day"] < today]
