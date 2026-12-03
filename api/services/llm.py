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
            with _lock:
                u = r.usage
                usage["calls"] += 1
                usage["input"] += getattr(u, "input_tokens", 0) or 0
                usage["output"] += getattr(u, "output_tokens", 0) or 0
                details = getattr(u, "input_tokens_details", None)
                usage["cached"] += getattr(details, "cached_tokens", 0) or 0 if details else 0
            return json.loads(r.output_text)
        except Exception as e:  # réseau, 429, JSON tronqué...
            last = e
            logger.warning("LLM %s attempt %d failed: %s", model, attempt + 1, str(e)[:200])
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"LLM call failed: {last}")
