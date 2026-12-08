#!/bin/bash
# Banc d'essai : remet la copie de la base (branche Neon « bench ») à l'état
# de la production, puis rejoue les cas. Jamais sur la vraie base.
set -e
cd "$(dirname "$0")/../.."
export PATH=/Users/leocouedor/.nvm/versions/node/v24.21.0/bin:$PATH
PROJECT=cool-haze-78267852
npx -y neonctl branches reset bench --parent --project-id $PROJECT >/dev/null 2>&1
DATABASE_URL="$(npx -y neonctl connection-string bench --project-id $PROJECT 2>/dev/null)"
case "$DATABASE_URL" in *ep-hidden-forest*|"") echo "copie introuvable, arrêt"; exit 1;; esac
export DATABASE_URL MUSESTER_BENCH=1
cd api && exec myenv/bin/python -u ../tools/bench/bench.py "$@"
