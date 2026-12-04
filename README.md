# Musester

Musester compose des playlists Spotify à partir de titres que tu choisis : chaque matin, une à quatre playlists du jour autour des sons qui te font envie, et « Mes playlists », gardées, construites autour d'un titre et de sa scène (les artistes qu'écoute le même public). Il s'appuie sur tes likes, tes écoutes réelles, tes corrections et une découverte qui s'agrandit chaque nuit. Spotify reste le lecteur.

Détails de conception : [ARCHITECTURE.md](ARCHITECTURE.md).

## Stack

- **API** : Python / Flask, gunicorn, hébergée sur Render (`musester.onrender.com`).
- **Front** : HTML/CSS/JS vanilla, mobile-first, hébergé sur Vercel (`musester.vercel.app`, root `web/`).
- **Base** : PostgreSQL Neon en prod, SQLite en local. Le schéma est créé et migré automatiquement au démarrage.
- **Services** :
  - Spotify Web API ;
  - OpenAI (`gpt-6.1-terra` pour la classification et la découverte, `gpt-6-luna` pour les questions et le texte libre) ;
  - Deezer (BPM, fans, artistes proches, extraits ; bloqué depuis Render, utilisé depuis GitHub Actions) ;
  - lrclib (paroles, détection d'instrumental).
- **Tâches planifiées** (GitHub Actions) :
  - collecte horaire des écoutes via `POST /api/cron/collect`, qui fait aussi le ménage quotidien de la base ;
  - chaque nuit : exploration de proche en proche (`tools/crawl`) et analyse audio Essentia (`tools/essentia`).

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
| `GET /api/status`, `/api/home` | Compteurs, génération du jour, tâches en cours |
| `POST /api/prep`, `/api/collect` | Synchro et analyse (tâche), collecte des écoutes |
| `GET /api/today`, `/api/today/suggestions` | Questions du matin, titres proposés |
| `POST /api/generate` | Playlists du jour : `{mode: auto\|guided\|again, answers?, context?}` (tâche) |
| `GET /api/playlists`, `POST …/track/:id/remove`, `GET\|POST …/duel` | Playlists, retrait d'un titre, duels |
| `GET\|POST /api/mine`, `POST\|DELETE /api/mine/:id` | « Mes playlists » à partir d'un titre |
| `GET\|POST /api/radio…` | Radio |
| `GET /api/track/:id` et sous-routes | Fiche d'un titre, corrections |
| `GET\|POST /api/arbitrage`, `POST /api/previews` | « À trancher », extraits |
| `GET /api/browse`, `/api/search`, `/api/spotify/search`, `/api/discovery`, `/api/suggestions` | Bibliothèque, recherche, découvertes |
| `GET\|POST\|PUT /api/rules…`, `PUT /api/priority`, `GET\|PUT /api/settings` | Règles, statuts, réglages |
| `POST /api/import/history` | Import de l'historique étendu Spotify |
| `GET /api/history` | Historique des générations |
