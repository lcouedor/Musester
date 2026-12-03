# Essentia : évaluation (étape 6)

Prototype réalisé le 03/12/2026, **avant toute décision**. Rien n'est branché dans le moteur.

## Ce qui a été mesuré

**Installation** : `pip install essentia-tensorflow` fonctionne sur macOS Apple Silicon (Python 3.13) en une vingtaine de secondes, et sous Linux (GitHub Actions). Les modèles pèsent 22 Mo au total (`models.sh`) : extracteur Discogs-EffNet (18 Mo), MusiCNN (3 Mo), puis une tête de 0,5 Mo par caractéristique.

**Jeu de test** : 50 titres connus, aux caractéristiques évidentes, étiquetés à la main (instrumental ou chanté, ambiance dominante, dansant ou non). Deezer n'avait pas d'extrait pour 4 d'entre eux. Script : `proto_known_tracks.py`, résultats bruts : `proto_results.json`.

| Mesure | Résultat |
|---|---|
| Instrumental ou chanté | **43/46** |
| Dansant ou non | **38/46** |
| Ambiance dominante (joyeux, triste, rageur, apaisé) | 32/46 (les modèles ne s'excluent pas : un titre peut être triste *et* apaisé) |
| Embedding : le voisin le plus proche a la même ambiance | 33/46 |
| Temps d'analyse | **1,55 s par titre** (Mac M), + 0,3 s de téléchargement de l'extrait |
| Stockage | 5 Ko par titre (embedding de 1 280 floats), soit environ 6 Mo pour 1 200 titres |

**Erreurs typiques** : Metallica et Slayer sont jugés « instrumentaux ». L'extrait de 30 s de Deezer tombe sur un passage de guitare : c'est la limite principale, puisqu'on analyse un extrait et non le morceau. Le BPM d'un morceau ambient (Max Richter) n'a pas de sens.

## Coût

- **Lot initial** : environ 1 200 titres × 1,5 à 4 s, soit 30 à 80 min sur un runner GitHub Actions gratuit (dépôt public).
- **Suivi** : quelques secondes par jour (titres pas encore analysés).
- **Neon** : environ 6 Mo, pgvector inclus dans toutes les offres.
- **API web** : aucun impact. Essentia tourne dans un workflow à part, jamais sur Render.

## Avis

Essentia est fiable pour **voix ou instrumental** et **dansant**, et utile pour l'agressivité et l'énergie. L'embedding regroupe bien les titres qui se ressemblent. Il ne remplace pas l'IA pour la famille, le sous-genre ou les contextes. Recommandation : en faire une **troisième source**, avec une confiance modeste (≈ 0,6) au début, puis pondérée caractéristique par caractéristique d'après la comparaison avec tes fiches vérifiées. Les corrections humaines priment toujours.

## Étape suivante (ta décision)

1. Ajouter le secret `DATABASE_URL` (URL Neon) au dépôt GitHub.
2. Lancer **Actions → essentia-eval → Run workflow** (lecture seule). Le workflow compare l'IA et Essentia sur les caractéristiques que tu as corrigées à la main (`compare_reviewed.py`) et dépose le tableau `essentia_vs_ai.json`.
3. Si c'est concluant : table `audio_analysis` + `CREATE EXTENSION vector`, workflow nocturne incrémental, puis embedding dans `sound_similarity`. Ce travail est déjà décrit dans le récap.

## En production (5.9)

`analyze.py` analyse les titres qui ne l'ont pas encore été, et range les mesures dans `audio_analysis`.
- Ordre : likés d'abord, puis découvertes, puis titres souvent écoutés.
- L'app s'en sert ensuite pour fusionner l'audio avec l'IA, pour la ressemblance sonore et pour l'écran « À trancher ».
- Lancement :
  - depuis ton PC : `DATABASE_URL=… ESSENTIA_MODELS=models python tools/essentia/analyze.py` ;
  - automatiquement : workflow `audio-analysis`, chaque nuit.
