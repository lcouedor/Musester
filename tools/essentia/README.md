# Analyse audio (Essentia)

Chaque nuit, le workflow GitHub `audio-analysis` écoute l'extrait de 30 s (Deezer) des titres pas encore analysés et range les mesures dans la table `audio_analysis` :
- les probabilités brutes des modèles (voix/instrumental, dansant, agressif, détendu, joyeux, triste, éveil et valence DEAM, tempo) ;
- l'empreinte sonore (Discogs-EffNet), qui sert à la ressemblance entre titres.

Ordre de passage : likés d'abord, puis découvertes, puis titres souvent écoutés. Rien ne tourne sur Render.

L'app déduit de ces mesures l'énergie, la voix, la danse et le tempo (`api/engine/audio.py`), les fusionne avec l'avis de l'IA, et envoie les désaccords nets dans « À trancher ». Tes corrections priment toujours.

Limite connue : on analyse un extrait, pas le morceau. Un passage instrumental au milieu d'un titre chanté peut tromper la détection de voix (seuil relevé pour les titres agressifs).

## Lancer à la main

```bash
sh tools/essentia/models.sh models
DATABASE_URL=… ESSENTIA_MODELS=models python tools/essentia/analyze.py --limit 400
```
