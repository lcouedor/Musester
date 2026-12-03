"""Client Spotify Web API minimal, écrit contre l'API actuelle (migration
février 2026) plutôt que via spotipy, qui appelle encore des endpoints retirés
(/tracks?ids, /users/{id}/playlists, /playlists/{id}/tracks...).

Règles :
- Endpoints playlist en /items (fallback /tracks pour les apps encore sur
  l'ancien régime).
- Création via POST /me/playlists (fallback /users/{id}/playlists).
- Batch /artists?ids peut être retiré pour les apps Dev Mode : fallback
  automatique en appels unitaires.
- Search : limit max 10.
- 429 : on respecte Retry-After.
"""
import logging
import time
from typing import Iterator, Optional

import requests

logger = logging.getLogger(__name__)

API = "https://api.spotify.com/v1"


class SpotifyError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(f"Spotify {status}: {message}")
        self.status = status


class Spotify:
    def __init__(self, access_token: str):
        self._s = requests.Session()
        self._s.headers["Authorization"] = f"Bearer {access_token}"
        self._batch_artists_ok = True

    # ------------------------------------------------------------------ core
    def _req(self, method: str, path: str, params=None, json=None, retries: int = 5):
        url = path if path.startswith("http") else API + path
        for attempt in range(retries):
            try:
                r = self._s.request(method, url, params=params, json=json, timeout=20)
            except requests.RequestException as e:
                if attempt == retries - 1:
                    raise SpotifyError(0, str(e))
                time.sleep(1 + attempt)
                continue
            if r.status_code == 429:
                wait = min(int(r.headers.get("Retry-After", "2") or 2), 30)
                logger.warning("Spotify 429 on %s — waiting %ss", path, wait)
                time.sleep(wait + 0.5)
                continue
            if r.status_code >= 500 and attempt < retries - 1:
                time.sleep(1 + attempt)
                continue
            if r.status_code >= 400:
                try:
                    msg = r.json().get("error", {}).get("message", r.text[:200])
                except Exception:
                    msg = r.text[:200]
                raise SpotifyError(r.status_code, msg)
            if r.status_code == 204 or not r.content:
                return {}
            try:
                return r.json()
            except ValueError:
                return {}
        raise SpotifyError(429, "rate limited")

    def get(self, path, **params):
        return self._req("GET", path, params=params or None)

    def _pages(self, path: str, params: dict, key: Optional[str] = None) -> Iterator[dict]:
        data = self.get(path, **params)
        while True:
            page = data[key] if key else data
            for item in page.get("items", []):
                yield item
            nxt = page.get("next")
            if not nxt:
                return
            data = self.get(nxt)

    # ------------------------------------------------------------- profile
    def me(self) -> dict:
        return self.get("/me")

    # ------------------------------------------------------------- library
    def saved_tracks(self, stop_at_known=None) -> Iterator[dict]:
        """Yield {added_at, track}. Si stop_at_known(track_id, added_at) est
        fourni et renvoie True, on arrête la pagination (sync incrémental)."""
        for item in self._pages("/me/tracks", {"limit": 50}):
            t = item.get("track")
            if not t or not t.get("id"):
                continue
            if stop_at_known and stop_at_known(t["id"], item.get("added_at")):
                return
            yield item

    def saved_tracks_total(self) -> int:
        return self.get("/me/tracks", limit=1).get("total", 0)

    def saved_albums(self) -> Iterator[dict]:
        yield from self._pages("/me/albums", {"limit": 50})

    def followed_artists(self) -> Iterator[dict]:
        yield from self._pages("/me/following", {"type": "artist", "limit": 50}, key="artists")

    def top(self, kind: str, term: str, limit: int = 50) -> list:
        try:
            return self.get(f"/me/top/{kind}", time_range=term, limit=limit).get("items", [])
        except SpotifyError as e:
            logger.warning("top %s/%s failed: %s", kind, term, e)
            return []

    def recently_played(self, after_ms: Optional[int] = None) -> list:
        params = {"limit": 50}
        if after_ms:
            params["after"] = after_ms
        return self.get("/me/player/recently-played", **params).get("items", [])

    # ------------------------------------------------------------- catalog
    def tracks(self, ids: list) -> list:
        """Métadonnées de titres (batch de 50, sinon un par un)."""
        out = []
        try:
            for i in range(0, len(ids), 50):
                out.extend(t for t in self.get("/tracks", ids=",".join(ids[i:i + 50])).get("tracks", []) if t)
            return out
        except SpotifyError as e:
            if e.status not in (403, 404, 410, 400):
                raise
        for tid in ids[len(out):]:
            try:
                out.append(self.get(f"/tracks/{tid}"))
            except SpotifyError as e:
                if e.status != 404:
                    raise
        return out

    def artists(self, ids: list) -> list:
        out = []
        if self._batch_artists_ok:
            try:
                for i in range(0, len(ids), 50):
                    out.extend(a for a in self.get("/artists", ids=",".join(ids[i:i + 50])).get("artists", []) if a)
                return out
            except SpotifyError as e:
                if e.status not in (403, 404, 410, 400):
                    raise
                logger.info("Batch /artists indisponible (%s) — fallback unitaire", e.status)
                self._batch_artists_ok = False
                out = []
        for aid in ids:
            try:
                out.append(self.get(f"/artists/{aid}"))
            except SpotifyError as e:
                if e.status == 404:
                    continue
                raise
        return out

    def artist_albums(self, artist_id: str, limit: int = 20) -> list:
        out = []
        for a in self._pages(f"/artists/{artist_id}/albums", {"include_groups": "album,single", "limit": 10}):
            out.append(a)
            if len(out) >= limit:
                break
        return out

    def artist_top_tracks(self, artist_id: str):
        """Retiré pour les nouvelles apps Dev Mode : None si indisponible."""
        try:
            return self.get(f"/artists/{artist_id}/top-tracks", market="FR").get("tracks", [])
        except SpotifyError as e:
            if e.status in (403, 404, 410, 400):
                return None
            raise

    def album(self, album_id: str) -> dict:
        return self.get(f"/albums/{album_id}")

    def album_tracks(self, album_id: str) -> list:
        return list(self._pages(f"/albums/{album_id}/tracks", {"limit": 50}))

    # ------------------------------------------------------------- lecteur
    def playback(self) -> dict:
        """État du lecteur ({} si rien ne joue / aucun appareil)."""
        return self.get("/me/player") or {}

    def user_queue(self) -> list:
        return (self.get("/me/player/queue") or {}).get("queue") or []

    def add_to_queue(self, track_id: str, device_id: str = None):
        params = {"uri": f"spotify:track:{track_id}"}
        if device_id:
            params["device_id"] = device_id
        return self._req("POST", "/me/player/queue", params=params)

    def play_context(self, context_uri: str, device_id: str = None):
        return self._req("PUT", "/me/player/play", params={"device_id": device_id} if device_id else None,
                         json={"context_uri": context_uri})

    def devices(self) -> list:
        return (self.get("/me/player/devices") or {}).get("devices") or []

    def search_tracks(self, query: str, limit: int = 10) -> list:
        return self.get("/search", q=query, type="track", limit=min(limit, 10)).get("tracks", {}).get("items", [])

    def search_artists(self, query: str, limit: int = 5) -> list:
        return self.get("/search", q=query, type="artist", limit=min(limit, 10)).get("artists", {}).get("items", [])

    # ------------------------------------------------------------ playlists
    def create_playlist(self, user_id: str, name: str, description: str) -> dict:
        body = {"name": name, "public": False, "description": description[:300]}
        try:
            return self._req("POST", "/me/playlists", json=body)
        except SpotifyError as e:
            if e.status not in (404, 405, 403):
                raise
            return self._req("POST", f"/users/{user_id}/playlists", json=body)

    def update_details(self, playlist_id: str, name: str = None, description: str = None):
        body = {}
        if name is not None:
            body["name"] = name
        if description is not None:
            body["description"] = description[:300]
        if body:
            self._req("PUT", f"/playlists/{playlist_id}", json=body)

    def _items_call(self, method: str, playlist_id: str, body: dict):
        try:
            return self._req(method, f"/playlists/{playlist_id}/items", json=body)
        except SpotifyError as e:
            if e.status not in (404, 405):
                raise
            return self._req(method, f"/playlists/{playlist_id}/tracks", json=body)

    def replace_items(self, playlist_id: str, track_ids: list):
        uris = [f"spotify:track:{t}" for t in track_ids]
        self._items_call("PUT", playlist_id, {"uris": uris[:100]})
        for i in range(100, len(uris), 100):
            self._items_call("POST", playlist_id, {"uris": uris[i:i + 100]})

    def playlist_exists(self, playlist_id: str) -> bool:
        try:
            self.get(f"/playlists/{playlist_id}", fields="id")
            return True
        except SpotifyError as e:
            if e.status in (404, 400):
                return False
            raise

    def delete_playlist(self, playlist_id: str):
        """Sur Spotify, « supprimer » sa propre playlist = ne plus la suivre."""
        try:
            self._req("DELETE", f"/playlists/{playlist_id}/followers")
        except SpotifyError as e:
            if e.status not in (404, 405, 403, 410):
                raise
            self._req("DELETE", "/me/library", params={"uris": f"spotify:playlist:{playlist_id}"})
