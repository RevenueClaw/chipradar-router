# chipradar-router

Route your OpenRouter calls with **ChipRadar's live door telemetry** — and keep every token client-side. ChipRadar probes 35+ OpenRouter doors on a billed schedule (sustained decode tok/s on 512–768-token generations, hidden thinking-token tax, stability, tail latency, capability flags); this wrapper consumes that ranking and does the rest from **your** machine with **your** keys. No proxy, no egress of your prompts through us.

## Why this exists
Short probes measure prefill, not decode. We learned that the hard way: a door that looked 1.6x faster on our canary `tok/s` was *slower* end-to-end on real 512–768-token worker tasks, and reasoning models can bill 7,000+ hidden thinking tokens your sticker price never shows. ChipRadar now probes sustained decode separately and prices the thinking tax per door — this router picks with those numbers.

## Install
```bash
pip install chipradar-router            # PyPI
npm install chipradar-router            # or: github:RevenueClaw/chipradar-router#main
```

## Python
```python
from chipradar_router import chat

out = chat(
    [{"role": "user", "content": "Summarize this changelog in 5 bullets"}],
    openrouter_key="sk-or-...",     # your OpenRouter key
    chipradar_key="sk_cr_...",      # your ChipRadar key (Pro/Enterprise or metered)
    metric="sustained",             # rank by steady-state decode, not burst
    require_tools=True, min_context=200_000,
    max_tokens=800,
)
print(out["response"]["choices"][0]["message"]["content"])
print("served by:", out["route_used"]["provider"], "after", out["attempts"], "attempt(s)")
```

## TypeScript
```ts
import { chat } from "chipradar-router";

const { response, routeUsed } = await chat({
  chipradarKey: "sk_cr_...", openrouterKey: "sk-or-...",
  messages: [{ role: "user", content: "hello" }],
  metric: "sustained", maxAttempts: 3,
});
```

## Failover semantics
The oracle returns `[best, ...failover]`; requests go straight to OpenRouter with the door pinned (`provider.order=[pin]`, `allow_fallbacks:false`). On **429 / 502 / 503 / timeout**, the client backs off and walks the chain. Other errors (400/401 — bad request or key) propagate immediately; a broken prompt is not the door's fault. Every response carries `route_used` (incl. `sustained_tok_s`, `effective_output_usd_per_mtok`, `stability_score_7d`) so you can log which door actually served you.

## Access
`GET /api/v1/route` = ChipRadar Pro ($49/mo) or Enterprise ($199/mo) keys — or metered x402 pay-per-call (`?metered=1`, USDC on Base) with no subscription. Telemetry behind every ranking: https://chipradar.io/cloud-inference · docs: https://chipradar.io/api

MIT © RevenueClaw
