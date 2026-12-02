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
from contextlib import contextmanager

DATABASE_URL = os.getenv("DATABASE_URL")
SQLITE_PATH = os.path.join(os.path.dirname(__file__), "musester.db")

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

    def _get_pool():
        global _pool
        with _pool_lock:
            if _pool is None:
                _pool = psycopg2.pool.ThreadedConnectionPool(
                    1, _MAXCONN, DATABASE_URL,
                    cursor_factory=psycopg2.extras.RealDictCursor,
                    keepalives=1, keepalives_idle=30,
                )
            return _pool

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
            raw = pool.getconn()
        except Exception:
            _slots.release()
            raise
        bad = False
        try:
            if raw.closed:
                pool.putconn(raw, close=True)
                raw = pool.getconn()
            conn = _PgConn(raw)
            yield conn
            raw.commit()
        except psycopg2.OperationalError:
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
                pool.putconn(raw, close=bad)
            finally:
                _slots.release()

else:
    PH = "?"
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


def fetchall(sql: str, params=()) -> list[dict]:
    with db_conn() as conn:
        return [dict(r) for r in conn.execute(q(sql), params).fetchall()]


def fetchone(sql: str, params=()):
    with db_conn() as conn:
        row = conn.execute(q(sql), params).fetchone()
    return dict(row) if row else None


def execute(sql: str, params=()):
    with db_conn() as conn:
        conn.execute(q(sql), params)


def executemany(sql: str, rows: list):
    if not rows:
        return
    with db_conn() as conn:
        conn.executemany(q(sql), rows)
