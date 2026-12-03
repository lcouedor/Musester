#!/bin/sh
# Télécharge les modèles Essentia utilisés (≈ 22 Mo) dans le dossier donné.
set -e
D=${1:-models}; mkdir -p "$D"; cd "$D"
B=https://essentia.upf.edu/models
curl -sfLO $B/feature-extractors/discogs-effnet/discogs-effnet-bs64-1.pb
curl -sfLO $B/feature-extractors/musicnn/msd-musicnn-1.pb
curl -sfLO $B/classification-heads/deam/deam-msd-musicnn-2.pb
for h in mood_happy mood_sad mood_aggressive mood_relaxed danceability voice_instrumental; do
  curl -sfLO $B/classification-heads/$h/$h-discogs-effnet-1.pb
  curl -sfL $B/classification-heads/$h/$h-discogs-effnet-1.json -o $h.json
done
echo "modèles dans $D"
