"""Accès base de données : SQLite en local, PostgreSQL (Neon) en prod.

Une seule base logique pour tout (tokens, bibliothèque, classifications,
historique). Le SQL écrit dans le reste de l'app est volontairement portable :
placeholders via PH, upserts `ON CONFLICT ... DO UPDATE` (supportés par les
deux), JSON stocké en TEXT, dates ISO-8601 UTC en TEXT (comparables
lexicographiquement), pas d'auto-incrément (ids générés côté Python).
"""
import os
import sqlite3
import threading
import time
from contextlib import contextmanager

DATABASE_URL = os.getenv("DATABASE_URL")
SQLITE_PATH = os.getenv("MUSESTER_SQLITE") or os.path.join(os.path.dirname(__file__), "musester.db")

if DATABASE_URL:
    import psycopg2
    import psycopg2.extras
    import psycopg2.pool

    PH = "%s"
    _pool = None
    _pool_lock = threading.Lock()
    _MAXCONN = 12
    # getconn() lève une erreur si le pool est vide au lieu d'attendre :
    # le sémaphore fait patienter les threads en trop.
    _slots = threading.BoundedSemaphore(_MAXCONN)
    # Neon met son compute en veille et coupe les connexions inactives, sans
    # que `raw.closed` le sache : une connexion restée au repos plus de
    # _IDLE_CHECK s est validée (SELECT 1) avant d'être rendue.
    _IDLE_CHECK = 20
    _last_used = {}
    RETRYABLE = (psycopg2.OperationalError, psycopg2.InterfaceError)

    def _get_pool():
        global _pool
        with _pool_lock:
            if _pool is None:
                _pool = psycopg2.pool.ThreadedConnectionPool(
                    1, _MAXCONN, DATABASE_URL,
                    cursor_factory=psycopg2.extras.RealDictCursor,
                    connect_timeout=10,
                    keepalives=1, keepalives_idle=30, keepalives_interval=10, keepalives_count=3,
                )
            return _pool

    def _alive(raw) -> bool:
        if raw.closed:
            return False
        if time.monotonic() - _last_used.get(id(raw), 0) < _IDLE_CHECK:
            return True
        try:
            with raw.cursor() as c:
                c.execute("SELECT 1")
            raw.rollback()
            return True
        except Exception:
            return False

    def _checkout(pool):
        """Connexion valide : jusqu'à 3 essais, les connexions mortes sont jetées."""
        for _ in range(3):
            raw = pool.getconn()
            if _alive(raw):
                return raw
            _last_used.pop(id(raw), None)
            pool.putconn(raw, close=True)
        return pool.getconn()

    class _PgConn:
        def __init__(self, raw):
            self._raw = raw
            self._cur = raw.cursor()

        def execute(self, sql, params=()):
            self._cur.execute(sql, params or ())
            return self._cur

        def executemany(self, sql, rows):
            if rows:
                psycopg2.extras.execute_batch(self._cur, sql, rows, page_size=200)

    @contextmanager
    def db_conn(_path=None):
        pool = _get_pool()
        _slots.acquire()
        try:
            raw = _checkout(pool)
        except Exception:
            _slots.release()
            raise
        bad = False
        try:
            conn = _PgConn(raw)
            yield conn
            raw.commit()
        except RETRYABLE:
            bad = True
            try:
                raw.rollback()
            except Exception:
                pass
            raise
        except Exception:
            try:
                raw.rollback()
            except Exception:
                bad = True
            raise
        finally:
            try:
                if bad:
                    _last_used.pop(id(raw), None)
                else:
                    _last_used[id(raw)] = time.monotonic()
                pool.putconn(raw, close=bad)
            finally:
                _slots.release()

else:
    PH = "?"
    RETRYABLE = (sqlite3.OperationalError,)
    _sqlite_lock = threading.RLock()

    class _SqliteConn:
        def __init__(self, raw):
            self._raw = raw

        def execute(self, sql, params=()):
            return self._raw.execute(sql, params or ())

        def executemany(self, sql, rows):
            if rows:
                self._raw.executemany(sql, rows)

    @contextmanager
    def db_conn(_path=None):
        # Un verrou global : SQLite n'aime pas les écritures concurrentes et
        # ce mode ne sert qu'au dev local / aux tests.
        with _sqlite_lock:
            raw = sqlite3.connect(SQLITE_PATH, timeout=30)
            raw.row_factory = sqlite3.Row
            try:
                yield _SqliteConn(raw)
                raw.commit()
            except Exception:
                raw.rollback()
                raise
            finally:
                raw.close()


def q(sql: str) -> str:
    """Écrit les requêtes avec `?` partout, converti pour Postgres."""
    return sql.replace("?", PH) if PH != "?" else sql


def _read(fn):
    """Lecture : une seconde tentative si la connexion est tombée en route
    (veille de Neon, coupure réseau). Jamais pour les écritures."""
    try:
        return fn()
    except RETRYABLE:
        return fn()


def fetchall(sql: str, params=()) -> list[dict]:
    def go():
        with db_conn() as conn:
            return [dict(r) for r in conn.execute(q(sql), params).fetchall()]
    return _read(go)


def fetchone(sql: str, params=()):
    def go():
        with db_conn() as conn:
            row = conn.execute(q(sql), params).fetchone()
        return dict(row) if row else None
    return _read(go)


def execute(sql: str, params=()) -> int:
    """→ nombre de lignes touchées."""
    with db_conn() as conn:
        cur = conn.execute(q(sql), params)
        return max(0, getattr(cur, "rowcount", 0) or 0)


def executemany(sql: str, rows: list):
    if not rows:
        return
    with db_conn() as conn:
        conn.executemany(q(sql), rows)
