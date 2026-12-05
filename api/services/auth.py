"""OAuth Spotify + sessions applicatives par bearer token.

Pas de cookie de session : front (Vercel) et API (Render) sont sur deux
domaines, Safari/ITP tue les cookies tiers. Le token de session arrive dans le
fragment d'URL après login et vit dans le localStorage du front.
"""
import base64
import hashlib
import logging
import os
import secrets
import threading
import time
from typing import Optional
from urllib.parse import quote

import requests

import config
from db import fetchone, execute

logger = logging.getLogger(__name__)

SPOTIFY_AUTH_URL  = "https://accounts.spotify.com/authorize"
SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"

_refresh_lock = threading.Lock()

# Jetons au repos (5.32) : les jetons Spotify sont chiffrés en base (clé tirée
# d'un secret du serveur, jamais stockée en base) ; le jeton de session de
# l'app n'y est gardé que sous forme d'empreinte. Une fuite de la base seule
# ne donne donc accès à aucun compte.
_ENC = "enc:"
_HASH = "h:"
_fernet = None


def _f():
    global _fernet
    if _fernet is None:
        from cryptography.fernet import Fernet
        secret = os.getenv("TOKEN_KEY") or config.SPOTIFY_SECRET or "musester-dev"
        key = hashlib.sha256(b"musester-tokens|" + secret.encode()).digest()
        _fernet = Fernet(base64.urlsafe_b64encode(key))
    return _fernet


def _enc(v: str) -> str:
    return v if not v or v.startswith(_ENC) else _ENC + _f().encrypt(v.encode()).decode()


def _dec(v: str) -> Optional[str]:
    if not v or not v.startswith(_ENC):
        return v  # ancien jeton en clair : chiffré à la prochaine écriture
    try:
        return _f().decrypt(v[len(_ENC):].encode()).decode()
    except Exception:
        logger.warning("token decrypt failed (clé changée ?)")
        return None


def _hash(token: str) -> str:
    return _HASH + hashlib.sha256(token.encode()).hexdigest()


def encrypt_existing():
    """Au démarrage : chiffre les jetons encore en clair, remplace les jetons
    de session par leur empreinte (les sessions en cours restent valides)."""
    from db import fetchall
    for r in fetchall("SELECT user_id, access_token, refresh_token, session_token FROM tokens"):
        upd = {}
        if r["access_token"] and not r["access_token"].startswith(_ENC):
            upd["access_token"] = _enc(r["access_token"])
        if r["refresh_token"] and not r["refresh_token"].startswith(_ENC):
            upd["refresh_token"] = _enc(r["refresh_token"])
        if r["session_token"] and not r["session_token"].startswith(_HASH):
            upd["session_token"] = _hash(r["session_token"])
        if upd:
            sets = ", ".join(f"{k} = ?" for k in upd)
            execute(f"UPDATE tokens SET {sets} WHERE user_id = ?", (*upd.values(), r["user_id"]))


def get_auth_url(state: str) -> str:
    params = {
        "client_id":     config.SPOTIFY_ID,
        "response_type": "code",
        "redirect_uri":  config.SPOTIFY_REDIRECT,
        "scope":         config.SPOTIFY_LOGIN_SCOPE,
        "state":         state,
        "show_dialog":   "true",
    }
    return SPOTIFY_AUTH_URL + "?" + "&".join(f"{k}={quote(str(v))}" for k, v in params.items())


def exchange_code(code: str) -> dict:
    resp = requests.post(SPOTIFY_TOKEN_URL, data={
        "grant_type":   "authorization_code",
        "code":         code,
        "redirect_uri": config.SPOTIFY_REDIRECT,
    }, auth=(config.SPOTIFY_ID, config.SPOTIFY_SECRET), timeout=15)
    resp.raise_for_status()
    return resp.json()


def _refresh(refresh_token: str) -> dict:
    resp = requests.post(SPOTIFY_TOKEN_URL, data={
        "grant_type":    "refresh_token",
        "refresh_token": refresh_token,
    }, auth=(config.SPOTIFY_ID, config.SPOTIFY_SECRET), timeout=15)
    resp.raise_for_status()
    data = resp.json()
    data.setdefault("refresh_token", refresh_token)
    return data


def save_token(user_id: str, token_data: dict):
    expires_at = int(time.time()) + int(token_data["expires_in"])
    scope = token_data.get("scope")
    execute("""
        INSERT INTO tokens (user_id, access_token, refresh_token, expires_at, scope)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (user_id) DO UPDATE SET
            access_token  = excluded.access_token,
            refresh_token = excluded.refresh_token,
            expires_at    = excluded.expires_at,
            scope         = COALESCE(excluded.scope, tokens.scope)
    """, (user_id, _enc(token_data["access_token"]), _enc(token_data["refresh_token"]), expires_at, scope))


def get_valid_token(user_id: str) -> Optional[str]:
    row = fetchone("SELECT * FROM tokens WHERE user_id = ?", (user_id,))
    if not row:
        return None
    if row["expires_at"] - time.time() > 120 and _dec(row["access_token"]):
        return _dec(row["access_token"])
    with _refresh_lock:
        row = fetchone("SELECT * FROM tokens WHERE user_id = ?", (user_id,))
        if row["expires_at"] - time.time() > 120 and _dec(row["access_token"]):
            return _dec(row["access_token"])
        refresh = _dec(row["refresh_token"])
        if not refresh:
            raise RuntimeError("Jeton Spotify illisible : reconnecte-toi")
        data = _refresh(refresh)
        save_token(user_id, data)
        return data["access_token"]


def get_scopes(user_id: str) -> set:
    row = fetchone("SELECT scope FROM tokens WHERE user_id = ?", (user_id,))
    return set((row or {}).get("scope", "") .split()) if row and row.get("scope") else set()


def missing_scopes(user_id: str) -> list:
    have = get_scopes(user_id)
    return [s for s in config.SPOTIFY_SCOPE.split() if s not in have]


def all_user_ids() -> list:
    from db import fetchall
    return [r["user_id"] for r in fetchall("SELECT user_id FROM tokens")]


def create_session_token(user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    execute("UPDATE tokens SET session_token = ? WHERE user_id = ?", (_hash(token), user_id))
    return token


def get_user_id_by_session_token(token: str) -> Optional[str]:
    if not token:
        return None
    row = fetchone("SELECT user_id FROM tokens WHERE session_token = ?", (_hash(token),))
    if not row:
        # Session ouverte avant 5.32 (jeton en clair) : reconnue, puis convertie
        row = fetchone("SELECT user_id FROM tokens WHERE session_token = ?", (token,))
        if row:
            execute("UPDATE tokens SET session_token = ? WHERE user_id = ?", (_hash(token), row["user_id"]))
    return row["user_id"] if row else None


def clear_session_token(user_id: str):
    execute("UPDATE tokens SET session_token = NULL WHERE user_id = ?", (user_id,))
