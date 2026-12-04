import json
import re
import unicodedata
from datetime import datetime, timezone, timedelta

from db import fetchone, execute, fetchall


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s: str):
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        try:
            dt = datetime.fromisoformat(s[:19])
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def days_since(iso: str, ref: datetime = None) -> float:
    dt = parse_iso(iso)
    if not dt:
        return 1e6
    ref = ref or datetime.now(timezone.utc)
    return max(0.0, (ref - dt).total_seconds() / 86400)


def jloads(s, default=None):
    if s is None or s == "":
        return default
    if isinstance(s, (list, dict)):
        return s
    try:
        return json.loads(s)
    except (ValueError, TypeError):
        return default


def jdumps(v) -> str:
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


_PAREN = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]")
_DASH = re.compile(r"\s+-\s+.*$")


def norm(s: str) -> str:
    # Accents retirés mais lettres non latines gardées (cyrillique, japonais…) :
    # en ASCII strict, « Под одним солнцем » devenait '' et tous les titres
    # non latins d'un artiste passaient pour la même chanson
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold()
    s = s.replace("&", " and ")
    s = re.sub(r"[\W_]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def norm_title(s: str) -> str:
    """Titre sans suffixes de version : 'Time - Remastered 2010 (feat. X)' → 'time'."""
    s = _PAREN.sub("", s or "")
    s = _DASH.sub("", s)
    return norm(s)


# ------------------------------------------------------------- user state
def state_get(user_id: str, key: str, default=None):
    row = fetchone("SELECT value FROM user_state WHERE user_id = ? AND key = ?", (user_id, key))
    return jloads(row["value"], default) if row else default


def state_set(user_id: str, key: str, value):
    execute("""INSERT INTO user_state (user_id, key, value) VALUES (?, ?, ?)
               ON CONFLICT (user_id, key) DO UPDATE SET value = excluded.value""",
            (user_id, key, jdumps(value)))


def settings_get(user_id: str) -> dict:
    return {r["key"]: jloads(r["value"]) for r in
            fetchall("SELECT key, value FROM settings WHERE user_id = ?", (user_id,))}


def settings_set(user_id: str, key: str, value):
    execute("""INSERT INTO settings (user_id, key, value) VALUES (?, ?, ?)
               ON CONFLICT (user_id, key) DO UPDATE SET value = excluded.value""",
            (user_id, key, jdumps(value)))


def local_today(tz_name: str) -> str:
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(tz_name)).strftime("%Y-%m-%d")
    except Exception:
        return (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%d")
