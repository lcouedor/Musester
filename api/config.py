import os
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

REQUIRED_ENV_VARS = ["SPOTIFY_ID", "SPOTIFY_SECRET", "SPOTIFY_REDIRECT", "GPT_KEY"]


def _check_env():
    if os.getenv("MUSESTER_TESTING"):
        return
    missing = [k for k in REQUIRED_ENV_VARS if not os.getenv(k)]
    if missing:
        raise EnvironmentError(f"Missing required environment variables: {', '.join(missing)}")


_check_env()

# Spotify
SPOTIFY_ID       = os.getenv("SPOTIFY_ID")
SPOTIFY_SECRET   = os.getenv("SPOTIFY_SECRET")
SPOTIFY_REDIRECT = os.getenv("SPOTIFY_REDIRECT")
SPOTIFY_SCOPE    = " ".join([
    "user-library-read",
    "user-follow-read",
    "user-top-read",
    "user-read-recently-played",
    "playlist-read-private",
    "playlist-modify-private",
    "playlist-modify-public",
])
# Mode radio (facultatif, Spotify Premium) : lire l'état du lecteur et
# ajouter à la file d'attente. Demandés à la connexion, mais leur absence ne
# bloque rien d'autre (pas de bandeau « reconnexion nécessaire »).
RADIO_SCOPE = ["user-read-playback-state", "user-modify-playback-state"]
SPOTIFY_LOGIN_SCOPE = " ".join(SPOTIFY_SCOPE.split() + RADIO_SCOPE)

# OpenAI — gpt-4.1(-mini) est déprécié (arrêt janvier 2027).
# - Classification (one-shot par morceau, la qualité de la connaissance musicale
#   compte) : gpt-6.1-terra, sans raisonnement. ~1 $ pour 1500 morceaux, une fois.
# - Petits appels quotidiens (questions du jour, texte libre) : gpt-6-luna.
# - Suggestions de découverte (connaissance musicale fine) : gpt-6.1-terra.
GPT_KEY            = os.getenv("GPT_KEY")
MODEL_CLASSIFY     = os.getenv("MODEL_CLASSIFY", "gpt-6.1-terra")
MODEL_DISCOVERY    = os.getenv("MODEL_DISCOVERY", "gpt-6.1-terra")
MODEL_LIGHT        = os.getenv("MODEL_LIGHT", "gpt-6-luna")
CLASSIFY_BATCH     = 20
CLASSIFY_WORKERS   = 10
CLASSIFIER_VERSION = 1


# Route de collecte appelée par GitHub Actions : protégée par un jeton
# envoyé dans l'en-tête X-Cron-Token. CRON_TOKEN s'il est défini, sinon
# dérivé du secret Spotify (même valeur partout sans variable de plus).
import hashlib as _h
import hmac as _hm
CRON_TOKEN = os.getenv("CRON_TOKEN") or (
    _hm.new((SPOTIFY_SECRET or "").encode(), b"musester-cron", _h.sha256).hexdigest()[:40]
    if SPOTIFY_SECRET else None)

# Server
PORT         = int(os.getenv("PORT", 5001))
FRONTEND_URL = os.getenv("FRONTEND_URL", f"http://127.0.0.1:{PORT}").strip().rstrip("/")
TIMEZONE     = os.getenv("APP_TIMEZONE", "Europe/Paris")
