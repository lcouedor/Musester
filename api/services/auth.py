"""OAuth Spotify + sessions applicatives par bearer token.

Pas de cookie de session : front (Vercel) et API (Render) sont sur deux
domaines, Safari/ITP tue les cookies tiers. Le token de session arrive dans le
fragment d'URL après login et vit dans le localStorage du front.
"""
import logging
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
    """, (user_id, token_data["access_token"], token_data["refresh_token"], expires_at, scope))


def get_valid_token(user_id: str) -> Optional[str]:
    row = fetchone("SELECT * FROM tokens WHERE user_id = ?", (user_id,))
    if not row:
        return None
    if row["expires_at"] - time.time() > 120:
        return row["access_token"]
    with _refresh_lock:
        row = fetchone("SELECT * FROM tokens WHERE user_id = ?", (user_id,))
        if row["expires_at"] - time.time() > 120:
            return row["access_token"]
        data = _refresh(row["refresh_token"])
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
    execute("UPDATE tokens SET session_token = ? WHERE user_id = ?", (token, user_id))
    return token


def get_user_id_by_session_token(token: str) -> Optional[str]:
    if not token:
        return None
    row = fetchone("SELECT user_id FROM tokens WHERE session_token = ?", (token,))
    return row["user_id"] if row else None


def clear_session_token(user_id: str):
    execute("UPDATE tokens SET session_token = NULL WHERE user_id = ?", (user_id,))
