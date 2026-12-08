"""Wrapper OpenAI (Responses API + Structured Outputs strict).

Le prompt système est toujours placé en premier et identique d'un appel à
l'autre pour profiter du cache de prompt (input mis en cache ~20x moins cher).
"""
import json
import logging
import os
import threading
import time

from openai import OpenAI

import config

logger = logging.getLogger(__name__)

_client = None
_lock = threading.Lock()
usage = {"input": 0, "cached": 0, "output": 0, "calls": 0}
by_name: dict = {}   # (nom, modèle) -> {"calls","input","cached","output"} depuis le démarrage

# Prix en dollars par million de jetons (entrée, entrée en cache, sortie).
PRICES = {"gpt-6.1-terra": (1.00, 0.05, 5.00), "gpt-6-luna": (0.10, 0.01, 0.50)}


def cost(model: str, inp: int, cached: int, out: int) -> float:
    """Coût en dollars ; les jetons en cache sont comptés dans inp."""
    p = PRICES.get(model)
    if not p:
        return 0.0
    return ((inp - cached) * p[0] + cached * p[1] + out * p[2]) / 1e6


def _record(name: str, model: str, inp: int, cached: int, out: int):
    k = (name, model)
    d = by_name.setdefault(k, {"calls": 0, "input": 0, "cached": 0, "output": 0})
    d["calls"] += 1
    d["input"] += inp
    d["cached"] += cached
    d["output"] += out
    try:
        from datetime import date
        from db import execute
        execute("""INSERT INTO llm_usage (day, name, model, calls, input, cached, output)
                   VALUES (?, ?, ?, 1, ?, ?, ?)
                   ON CONFLICT (day, name, model) DO UPDATE SET calls = llm_usage.calls + 1,
                     input = llm_usage.input + excluded.input, cached = llm_usage.cached + excluded.cached,
                     output = llm_usage.output + excluded.output""",
                (date.today().isoformat(), name, model, inp, cached, out))
    except Exception as e:  # le suivi ne doit jamais faire échouer un appel
        logger.debug("llm_usage: %s", e)


def _get():
    global _client
    if _client is None:
        _client = OpenAI(api_key=config.GPT_KEY, timeout=120, max_retries=2)
    return _client


def structured(model: str, system: str, user: str, schema: dict, name: str = "out",
               effort: str = "none", retries: int = 3) -> dict:
    if os.getenv("MUSESTER_TESTING") and not os.getenv("MUSESTER_ALLOW_LLM"):
        raise RuntimeError("LLM désactivé pendant les tests")
    last = None
    for attempt in range(retries):
        try:
            kwargs = dict(
                model=model,
                input=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                text={"format": {"type": "json_schema", "name": name, "schema": schema, "strict": True}},
            )
            if effort:
                kwargs["reasoning"] = {"effort": effort}
            r = _get().responses.create(**kwargs)
            u = r.usage
            inp = getattr(u, "input_tokens", 0) or 0
            out = getattr(u, "output_tokens", 0) or 0
            details = getattr(u, "input_tokens_details", None)
            cached = (getattr(details, "cached_tokens", 0) or 0) if details else 0
            with _lock:
                usage["calls"] += 1
                usage["input"] += inp
                usage["output"] += out
                usage["cached"] += cached
                _record(name, model, inp, cached, out)
            return json.loads(r.output_text)
        except Exception as e:  # réseau, 429, JSON tronqué...
            last = e
            logger.warning("LLM %s attempt %d failed: %s", model, attempt + 1, str(e)[:200])
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"LLM call failed: {last}")
