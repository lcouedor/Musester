"""Tâches longues exécutées dans un thread détaché, suivies par poll.

L'état vit en base (pas en mémoire) pour survivre aux redémarrages du process
côté poll. Un thread tué par un redémarrage laisse un job « running » qui ne
bouge plus : il est considéré mort après STALE_SECONDS sans mise à jour, et
toutes les tâches sont idempotentes/reprenables, donc il suffit de relancer.
"""
import json
import logging
import threading
import time
import traceback
import uuid

from db import execute, fetchone

logger = logging.getLogger(__name__)

STALE_SECONDS = 300
_TTL_SECONDS = 24 * 3600
_local_running = {}
_threads = {}
_local_lock = threading.Lock()


class Cancelled(Exception):
    pass


class Job:
    def __init__(self, job_id: str):
        self.id = job_id
        self._last_write = 0.0

    def update(self, message: str = None, progress=None, force: bool = False):
        now = time.time()
        if not force and now - self._last_write < 1.0:
            return
        self._last_write = now
        sets, params = ["updated_at = ?"], [now]
        if message is not None:
            sets.append("message = ?")
            params.append(message)
        if progress is not None:
            sets.append("progress = ?")
            params.append(json.dumps(progress))
        params.append(self.id)
        execute(f"UPDATE jobs SET {', '.join(sets)} WHERE id = ?", params)

    def check_cancel(self):
        row = fetchone("SELECT cancelled FROM jobs WHERE id = ?", (self.id,))
        if row and row["cancelled"]:
            raise Cancelled()


def _row(job_id):
    row = fetchone("SELECT * FROM jobs WHERE id = ?", (job_id,))
    if not row:
        return None
    d = dict(row)
    d["progress"] = json.loads(d["progress"]) if d.get("progress") else None
    d["result"] = json.loads(d["result"]) if d.get("result") else None
    d["stale"] = d["status"] == "running" and time.time() - d["updated_at"] > STALE_SECONDS
    d["interrupted"] = d["stale"] or (d["status"] == "error" and d.get("error") == INTERRUPTED)
    return d


INTERRUPTED = "Interrompue par une mise à jour du serveur"


def mark_orphans():
    """Au démarrage du process : les tâches « running » appartenaient au
    process précédent (redémarrage, mise en ligne) et ne finiront jamais."""
    try:
        execute("UPDATE jobs SET status = 'error', error = ?, updated_at = ? WHERE status = 'running'",
                (INTERRUPTED, time.time()))
    except Exception as e:  # la table peut ne pas exister encore
        logger.info("mark_orphans: %s", e)


def get(job_id: str):
    return _row(job_id)


def cancel(job_id: str):
    execute("UPDATE jobs SET cancelled = 1 WHERE id = ?", (job_id,))


def start(kind: str, user_id: str, fn, *args) -> str:
    """Lance fn(job, *args) dans un thread. Un seul job d'un même type par
    utilisateur à la fois dans ce process : renvoie l'id du job en cours."""
    key = f"{kind}:{user_id}"
    with _local_lock:
        existing = _local_running.get(key)
        if existing:
            th = _threads.get(existing)
            if th is not None and th.is_alive():
                return existing  # jamais deux jobs du même type en parallèle
        job_id = uuid.uuid4().hex
        _local_running[key] = job_id
    execute("""INSERT INTO jobs (id, status, message, progress, result, error, cancelled, updated_at, user_id)
               VALUES (?, 'running', 'Démarrage…', NULL, NULL, NULL, 0, ?, ?)""", (job_id, time.time(), user_id))
    execute("DELETE FROM jobs WHERE updated_at < ?", (time.time() - _TTL_SECONDS,))

    def run():
        job = Job(job_id)
        try:
            result = fn(job, *args)
            execute("UPDATE jobs SET status = 'done', message = 'Terminé', result = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(result, default=str), time.time(), job_id))
        except Cancelled:
            execute("UPDATE jobs SET status = 'cancelled', message = 'Annulé', updated_at = ? WHERE id = ?",
                    (time.time(), job_id))
        except Exception as e:
            logger.error("Job %s (%s) failed: %s", job_id, kind, traceback.format_exc())
            execute("UPDATE jobs SET status = 'error', error = ?, updated_at = ? WHERE id = ?",
                    (str(e)[:500], time.time(), job_id))
        finally:
            with _local_lock:
                if _local_running.get(key) == job_id:
                    _local_running.pop(key, None)
                _threads.pop(job_id, None)

    th = threading.Thread(target=run, daemon=True, name=f"job-{kind}")
    with _local_lock:
        _threads[job_id] = th
    th.start()
    return job_id


def running(kind: str, user_id: str):
    with _local_lock:
        jid = _local_running.get(f"{kind}:{user_id}")
    return jid
