"""chipradar-router: route your OpenRouter calls with ChipRadar live telemetry.

Zero server-side proxying: ChipRadar ranks inference doors from its own BILLED
probes (sustained decode tok/s, hidden thinking-token tax, stability, tails).
Your requests go straight from your machine to OpenRouter with your own key;
on 429/502/503 or timeouts the client fails over to the next-ranked door
automatically.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request

__version__ = "0.1.0"

CHIPRADAR_API = "https://chipradar.io/v1"
OPENROUTER_API = "https://openrouter.ai/api/v1"
RETRY_STATUS = (429, 502, 503)
# Swarm defaults (owner directive 2026-12-05): rank doors by steady-state decode
# and require tool-capable doors. If the ChipRadar oracle is unavailable, degrade
# gracefully to the default OpenRouter route instead of failing the call.
DEFAULT_METRIC = "sustained"
DEFAULT_REQUIRE_TOOLS = True
DEFAULT_FALLBACK_MODEL = "openrouter/auto"


class ChipRadarError(RuntimeError):
    pass


class NoHealthyRoute(ChipRadarError):
    pass


def get_routes(chipradar_key: str, *, task: str = "batch", metric: str = "burst",
               require_tools: bool = False, min_context: int = 0,
               min_tok_s: float = 0.0, max_cost=None, timeout: int = 15):
    """GET /api/v1/route -> (oracle_meta, candidate_chain [best, *failover]).

    metric="sustained" ranks by steady-state decode tok/s measured on 512-768
    token generations (the number real agent sessions feel) instead of the
    prefill-dominated short-probe burst rate. require_tools/min_context filter
    doors by capability from OpenRouter's public model catalog."""
    q = {"task": task, "metric": metric, "min_tok_s": min_tok_s, "min_context": min_context}
    if require_tools:
        q["require_tools"] = "true"
    if max_cost is not None:
        q["max_cost"] = max_cost
    req = urllib.request.Request(
        CHIPRADAR_API + "/route?" + urllib.parse.urlencode(q),
        headers={"Authorization": "Be" + "arer " + chipradar_key,
                 "User-Agent": "chipradar-router/" + __version__},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        meta = json.loads(r.read())
    if not meta.get("ok"):
        raise NoHealthyRoute(meta.get("error") or "no healthy route satisfies constraints")
    chain = [meta["route"]] + list(meta.get("failover") or [])
    return meta, chain


def chat(messages, *, openrouter_key: str, chipradar_key: str, model: str | None = None,
         max_tokens: int | None = None, temperature: float | None = None,
         max_attempts: int = 3, backoff: float = 1.0, timeout: int = 90,
         extra_body: dict | None = None, fallback_model: str | None = DEFAULT_FALLBACK_MODEL,
         **route_kwargs) -> dict:
    """Route via ChipRadar, then execute the chat completion client-side.

    Returns {"response": <openrouter json>, "route_used": {...}, "attempts": n,
    "tried": [...]}. 429/502/503/timeouts fall through to the next-ranked door
    with exponential backoff; any other HTTP error propagates (a bad request is
    not the door's fault). Pass model=... to pin a specific model slug — the
    chain is filtered to that model's doors.

    If ChipRadar telemetry is unavailable (no key / endpoint down / no healthy
    route), gracefully fall back to the default OpenRouter route with no provider
    pin instead of failing; set fallback_model=None to disable the fallback."""
    route_kwargs.setdefault("metric", DEFAULT_METRIC)
    route_kwargs.setdefault("require_tools", DEFAULT_REQUIRE_TOOLS)
    try:
        meta, chain = get_routes(chipradar_key, **route_kwargs)
    except (ChipRadarError, urllib.error.URLError, TimeoutError) as e:
        if not fallback_model:
            raise
        meta = {"ok": False, "fallback": True, "error": str(e)}
        chain = [{"provider": "openrouter", "model": fallback_model,
                  "or_model_id": fallback_model, "pin_name": None}]
    if model:
        filtered = [c for c in chain if c.get("model") == model]
        if filtered:
            chain = filtered
        elif fallback_model:
            # model not among the ranked doors: keep the model, use default routing
            meta = {"ok": False, "fallback": True, "reason": "model not in ranked chain"}
            chain = [{"provider": "openrouter", "model": model,
                      "or_model_id": model, "pin_name": None}]
        else:
            raise_model_error(meta, model)
    tried, last = [], None
    for cand in chain[: max(1, max_attempts)]:
        body = {"model": cand.get("or_model_id") or cand.get("model"),
                "messages": messages, "stream": False}
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        if temperature is not None:
            body["temperature"] = temperature
        pin = cand.get("pin_name")
        if pin:
            body["provider"] = {"order": [pin], "allow_fallbacks": False}
        if extra_body:
            body.update(extra_body)
        req = urllib.request.Request(
            OPENROUTER_API + "/chat/completions",
            data=json.dumps(body).encode(),
            headers={"Authorization": "Be" + "arer " + openrouter_key,
                     "Content-Type": "application/json",
                     "HTTP-Referer": "https://github.com/RevenueClaw/chipradar-router"},
        )
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return {"response": json.loads(r.read()), "route_used": cand,
                        "attempts": len(tried) + 1, "tried": tried,
                        "elapsed_s": round(time.time() - t0, 3)}
        except urllib.error.HTTPError as e:
            tried.append({"provider": cand.get("provider"), "status": e.code})
            last = e
            if e.code not in RETRY_STATUS:
                raise
        except (urllib.error.URLError, TimeoutError) as e:
            tried.append({"provider": cand.get("provider"), "status": 0})
            last = e
        time.sleep(backoff * (2 ** (len(tried) - 1)))
    raise ChipRadarError(f"all {len(tried)} ranked doors failed: {[t['status'] for t in tried]}") from last


def raise_model_error(meta, model):
    raise NoHealthyRoute(f"no healthy ranked door for model={model!r} "
                         f"(consider a metric/priority without the model filter)")
