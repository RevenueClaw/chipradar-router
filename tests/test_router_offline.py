"""Offline smoke: failover chain executes door #2 after a 429 on door #1."""
import io, json, urllib.error, urllib.request
import pytest
import chipradar_router as cr

META = {"ok": True, "route": {"provider": "wafer", "model": "deepseek-v4.1-flash",
        "or_model_id": "deepseek/deepseek-v4.1-flash", "pin_name": "Wafer",
        "blended_cost_per_mtok": 0.1, "tok_s": 180, "err_rate": 0, "age_s": 10},
        "failover": [{"provider": "openrouter", "model": "qwen3.8-flash",
        "or_model_id": "qwen/qwen3.8-flash", "pin_name": None,
        "blended_cost_per_mtok": 0.2, "tok_s": 90, "err_rate": 0, "age_s": 5}]}

class Resp:
    def __init__(self, payload, status=200): self._p, self.status = payload, status
    def read(self): return json.dumps(self._p).encode()
    def __enter__(self): return self
    def __exit__(self, *a): return False

seq = []
def fake_urlopen(req, timeout=None):
    url = req.full_url
    if "/route" in url:
        return Resp(META)
    seq.append(json.loads(req.data))
    if len(seq) == 1:
        raise urllib.error.HTTPError(url, 429, "rate limited", {}, io.BytesIO(b"{}"))
    return Resp({"id": "gen-1", "choices": [{"message": {"content": "ok"}}]})

def test_failover_offline(monkeypatch):
    monkeypatch.setattr(cr.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(cr.time, "sleep", lambda s: None)
    out = cr.chat([{"role": "user", "content": "hi"}], openrouter_key="sk-or-x",
                  chipradar_key="sk_cr_x", backoff=0)
    assert out["response"]["id"] == "gen-1" and out["attempts"] == 2
    assert seq[0]["provider"] == {"order": ["Wafer"], "allow_fallbacks": False}
    assert "provider" not in seq[1]  # openrouter auto door: no pin
