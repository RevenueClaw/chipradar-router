/**
 * chipradar-router (TypeScript): route OpenRouter chat calls with ChipRadar
 * live telemetry. Zero server-side proxying — your key talks to OpenRouter
 * directly; 429/502/503/timeouts fall over to the next-ranked door.
 */
export const CHIPRADAR_API = "https://chipradar.io/api/v1";
export const OPENROUTER_API = "https://openrouter.ai/api/v1";
const RETRY_STATUS = [429, 502, 503];

export interface Door {
  provider: string; model: string; or_model_id?: string; pin_name?: string | null;
  blended_cost_per_mtok: number; tok_s: number; sustained_tok_s?: number | null;
  err_rate: number; age_s: number; stability_score_7d?: number | null;
  effective_output_usd_per_mtok?: number | null; thinking_tax_ratio?: number | null;
  context_length?: number | null; supports_tools?: number | null;
}
export interface OracleMeta { ok: boolean; route: Door; failover?: Door[]; metric?: string; }

export interface RouteOpts {
  task?: string; metric?: "burst" | "sustained"; requireTools?: boolean;
  minContext?: number; minTokS?: number; maxCost?: number; timeoutMs?: number;
}

export async function getRoutes(chipradarKey: string, opts: RouteOpts = {}):
    Promise<{ meta: OracleMeta; chain: Door[] }> {
  const q = new URLSearchParams({
    task: opts.task ?? "batch", metric: opts.metric ?? "burst",
    min_tok_s: String(opts.minTokS ?? 0), min_context: String(opts.minContext ?? 0),
  });
  if (opts.requireTools) q.set("require_tools", "true");
  if (opts.maxCost !== undefined) q.set("max_cost", String(opts.maxCost));
  const res = await fetch(`${CHIPRADAR_API}/route?${q}`, {
    headers: { Authorization: `Bearer ${chipradarKey}` },
    signal: AbortSignal.timeout(opts.timeoutMs ?? 15000),
  });
  const meta = (await res.json()) as OracleMeta;
  if (!meta.ok) throw new Error(meta ? (meta as any).error || "no healthy route" : "route lookup failed");
  return { meta, chain: [meta.route, ...(meta.failover ?? [])] };
}

export interface ChatOpts extends RouteOpts {
  chipradarKey: string; openrouterKey: string; messages: unknown[];
  model?: string; maxTokens?: number; temperature?: number;
  maxAttempts?: number; backoffMs?: number; timeoutMs?: number; extraBody?: Record<string, unknown>;
}

export async function chat(o: ChatOpts): Promise<{ response: any; routeUsed: Door; attempts: number }> {
  const { meta, chain } = await getRoutes(o.chipradarKey, o);
  let cands = chain;
  if (o.model) cands = chain.filter(c => c.model === o.model);
  const tried: { provider: string; status: number }[] = [];
  let lastErr: unknown;
  for (const c of cands.slice(0, Math.max(1, o.maxAttempts ?? 3))) {
    const body: Record<string, unknown> = {
      model: c.or_model_id ?? c.model, messages: o.messages, stream: false,
    };
    if (o.maxTokens !== undefined) body.max_tokens = o.maxTokens;
    if (o.temperature !== undefined) body.temperature = o.temperature;
    if (c.pin_name) body.provider = { order: [c.pin_name], allow_fallbacks: false };
    if (o.extraBody) Object.assign(body, o.extraBody);
    try {
      const res = await fetch(`${OPENROUTER_API}/chat/completions`, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${o.openrouterKey}`,
          "Content-Type": "application/json",
          "HTTP-Referer": "https://github.com/RevenueClaw/chipradar-router",
        },
        body: JSON.stringify(body),
        signal: AbortSignal.timeout(o.timeoutMs ?? 90000),
      });
      const json = await res.json();
      if (res.ok) return { response: json, routeUsed: c, attempts: tried.length + 1 };
      tried.push({ provider: c.provider, status: res.status });
      lastErr = new Error(`door ${c.provider} -> ${res.status}`);
      if (!RETRY_STATUS.includes(res.status)) throw lastErr;
    } catch (e) {
      if ((e as Error).message?.startsWith("door ")) throw e;
      tried.push({ provider: c.provider, status: 0 });
      lastErr = e;
    }
    await new Promise(r => setTimeout(r, (o.backoffMs ?? 1000) * 2 ** (tried.length - 1)));
  }
  throw new Error(`all ${tried.length} ranked doors failed: ` +
    tried.map(t => t.status).join(","));
}
