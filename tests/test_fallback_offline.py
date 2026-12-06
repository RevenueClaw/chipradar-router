"""Offline: when the ChipRadar oracle is unavailable, chat() degrades gracefully
to the default OpenRouter route (no provider pin) instead of raising."""
import io, json, urllib.error
import pytest
import chipradar_router as cr

seq = []
def fake_urlopen(req, timeout=None):
    url = req.full_url
    if "/route" in url:
        # oracle down: 403 Invalid API key / unreachable
        raise urllib.error.HTTPError(url, 403, "Invalid API key", {}, io.BytesIO(b'{"detail":"Invalid API key"}'))
    seq.append(json.loads(req.data))
    return _Resp({"id": "gen-fb", "choices": [{"message": {"content": "ok"}}]})

class _Resp:
    def __init__(self, payload, status=200): self._p, self.status = payload, status
    def read(self): return json.dumps(self._p).encode()
    def __enter__(self): return self
    def __exit__(self, *a): return False

def test_graceful_fallback(monkeypatch):
    monkeypatch.setattr(cr.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(cr.time, "sleep", lambda s: None)
    out = cr.chat([{"role": "user", "content": "hi"}], openrouter_key="sk-or-x",
                  chipradar_key="sk_cr_bad", backoff=0)
    assert out["response"]["id"] == "gen-fb"
    assert out["route_used"]["provider"] == "openrouter"
    assert out["route_used"]["model"] == cr.DEFAULT_FALLBACK_MODEL
    assert "provider" not in seq[0]  # default OpenRouter route: no pin
    assert seq[0]["model"] == cr.DEFAULT_FALLBACK_MODEL

def test_fallback_disabled_raises(monkeypatch):
    monkeypatch.setattr(cr.urllib.request, "urlopen", fake_urlopen)
    # with the fallback disabled, the oracle error propagates (HTTPError is a URLError)
    with pytest.raises(urllib.error.HTTPError):
        cr.chat([{"role": "user", "content": "hi"}], openrouter_key="sk-or-x",
                chipradar_key="sk_cr_bad", fallback_model=None)
