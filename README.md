# Musester

Musester prépare chaque jour des playlists Spotify adaptées à tes envies et à ton contexte (travail, route, sport, détente…). Il s'appuie sur tes likes, tes écoutes réelles, tes priorités personnelles et une découverte progressive. Spotify reste le lecteur : l'app compose, crée et met à jour les playlists, puis fait le ménage.

Détails de conception : [ARCHITECTURE.md](ARCHITECTURE.md).

## Stack

- **API** : Python / Flask, gunicorn, hébergée sur Render (`musester.onrender.com`).
- **Front** : HTML/CSS/JS vanilla, mobile-first, hébergé sur Vercel (`musester.vercel.app`, root `web/`).
- **Base** : PostgreSQL Neon en prod, SQLite en local. Le schéma est créé et migré automatiquement au démarrage.
- **Services** :
  - Spotify Web API ;
  - OpenAI (`gpt-6.1-terra` pour la classification et la découverte, `gpt-6-luna` pour les questions et le texte libre) ;
  - Deezer (BPM, popularité, artistes similaires) ;
  - lrclib (paroles, détection d'instrumental).
- **Cron** : GitHub Actions, collecte horaire des écoutes via `POST /api/cron/collect`.

## Dev local

```bash
cd api
python3 -m venv myenv && myenv/bin/pip install -r requirements.txt pytest
cp .env.example .env   # SPOTIFY_ID, SPOTIFY_SECRET, SPOTIFY_REDIRECT, GPT_KEY, SECRET_KEY, FRONTEND_URL
myenv/bin/python app.py   # http://127.0.0.1:5001
```

## Tests

```bash
cd api && MUSESTER_TESTING=1 myenv/bin/python -m pytest -q tests -p no:anyio
# contre un Postgres jetable :
MUSESTER_TESTING=1 DATABASE_URL=postgresql://… myenv/bin/python -m pytest -q tests/test_flow.py -p no:anyio
```

## Variables d'environnement (Render)

| Variable | Rôle |
|---|---|
| `SPOTIFY_ID`, `SPOTIFY_SECRET` | App Spotify |
| `SPOTIFY_REDIRECT` | `https://musester.onrender.com/auth/callback` |
| `GPT_KEY` | Clé OpenAI |
| `FRONTEND_URL` | `https://musester.vercel.app` (redirection après login + origine CORS) |
| `DATABASE_URL` | Neon, connexion poolée |
| `SECRET_KEY` | Générée par Render |
| `MODEL_CLASSIFY`, `MODEL_LIGHT`, `MODEL_DISCOVERY` | Facultatives, pour changer de modèle sans redéployer le code |

## API (bearer token)

| Endpoint | Rôle |
|---|---|
| `GET /auth/login`, `/auth/callback`, `/auth/me`, `/auth/logout` | OAuth Spotify |
| `GET /api/status` | Compteurs, génération du jour, jobs en cours |
| `POST /api/prep` | Synchro et analyse (job) |
| `GET /api/today` | Questions du jour + réponses préremplies |
| `POST /api/generate` | `{mode: auto\|guided\|again, answers?, context?}` (job) |
| `GET /api/jobs/:id` | Suivi d'un job |
| `GET /api/playlists?day=&detail=1` | Playlists gérées, mix, explications par titre |
| `GET /api/track/:id` | Caractéristiques, sources, confiance, fit par contexte, historique |
| `PUT /api/track/:id/feature` | Correction humaine d'une caractéristique |
| `PUT /api/priority` | Statut d'un artiste, album ou morceau |
| `GET /api/waves`, `/api/discovery`, `/api/history` | Vagues de likes, réserve de découverte, historique |
| `GET\|PUT /api/settings` | Paramètres du moteur |
