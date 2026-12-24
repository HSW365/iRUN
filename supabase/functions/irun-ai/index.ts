// iRun Brain: the central AI gateway for every iRun agent and tool.
// Every job is routed to the best model available for that kind of work. For important work several models
// answer at once and a judge model merges their answers into one final result, so iRun thinks as one brain.
//
// Free first. Lanes, in the order they are used when available:
//   - Pollinations catalog (GPT-6, Grok, Kimi, DeepSeek, Mistral, Llama, GLM, Flux images...) when POLLINATIONS_TOKEN is set
//   - Groq open models (gpt-oss-120b, Kimi K2, Llama 4, Llama 3.3 70B, Qwen 3...) when GROQ_API_KEY is set
//   - Pollinations free writer (no key)
//   - CallTwin relay (irun_settings calltwin_relay_url/token), short replies only
//   - Claude only when IRUN_BRAIN_CLAUDE=on (off by default so iRun never burns paid credit)
//
// POST body (owner PIN session, owner key, or the Supabase service key as Bearer for iRun's server engines):
//   { system, messages, max_tokens, job?, team?, show_work? }       -> { text, model, job, mode, team[], judge }
//   { a: "image", prompt, n?, width?, height?, raw? }              -> { images[{url, model}], best, prompt }
//   { a: "ig_report" }                                             -> { report } (iRun Instagram Agents weekly report)
//   { a: "status" }  (no sign-in)                                   -> live roster of models and routes
import { createClient } from "jsr:@supabase/supabase-js@2";
import { humanizeAnswer } from "./humanize.ts";

const SB_URL = Deno.env.get("SUPABASE_URL")!;
const SERVICE = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
const CLAUDE_KEY = Deno.env.get("ANTHROPIC_API_KEY") ?? Deno.env.get("CLAUDE_API_KEY") ?? "";
const CLAUDE_ON = (Deno.env.get("IRUN_BRAIN_CLAUDE") ?? "").toLowerCase() === "on";
const GROQ = Deno.env.get("GROQ_API_KEY") ?? "";
const POLL = Deno.env.get("POLLINATIONS_TOKEN") ?? Deno.env.get("POLLINATIONS_API_KEY") ?? "";
const BUCKET = "irun-ads";
const db = createClient(SB_URL, SERVICE, { auth: { persistSession: false } });
const cors = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type, x-hsw-owner",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { ...cors, "Content-Type": "application/json" } });

// ---------------------------------------------------------------- sign-in
async function pinSession(token: string) {
  const [exp, sig] = token.split(".");
  if (!exp || !sig || !(Number(exp) > Date.now())) return false;
  const { data } = await db.from("owner_pin").select("token_secret").eq("id", 1).maybeSingle();
  if (!data?.token_secret) return false;
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", enc.encode(data.token_secret), { name: "HMAC", hash: "SHA-256" }, false, ["verify"]);
  try {
    const raw = Uint8Array.from(atob(sig.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
    return await crypto.subtle.verify("HMAC", key, raw, enc.encode(exp));
  } catch { return false; }
}

const OWNER_PIN_URL = "https://lsxdlmrjrcivxwgfkpop.supabase.co/functions/v1/owner-pin";
const ownerSeen = new Map<string, number>();
async function ownerPin(req: Request, b?: Record<string, unknown> | null): Promise<boolean> {
  const t = String(req.headers.get("x-hsw-owner") || (b && b.owner_token) || "").trim();
  if (!t || t.length > 512) return false;
  const exp = ownerSeen.get(t);
  if (exp && exp > Date.now()) return true;
  try {
    const r = await fetch(OWNER_PIN_URL, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ a: "verify", token: t }), signal: AbortSignal.timeout(8000),
    });
    const j = await r.json().catch(() => null);
    if (j?.ok === true) { ownerSeen.set(t, Date.now() + 300_000); return true; }
  } catch (_) { /* owner-pin unreachable */ }
  ownerSeen.delete(t);
  return false;
}

// iRun's own server engines (GitHub workflows) send the Supabase service key as a Bearer token.
const serverSeen = new Map<string, number>();
async function serverKey(req: Request) {
  const t = (req.headers.get("authorization") ?? "").replace(/^Bearer\s+/i, "").trim();
  if (!t || t.length < 20) return false;
  if (t === SERVICE) return true;
  if ((serverSeen.get(t) ?? 0) > Date.now()) return true;
  try { // a service-role key in another format: proven by an admin-only call
    const probe = createClient(SB_URL, t, { auth: { persistSession: false } });
    const { error } = await probe.auth.admin.listUsers({ page: 1, perPage: 1 });
    if (!error) { serverSeen.set(t, Date.now() + 600_000); return true; }
  } catch (_) { /* not a service key */ }
  return false;
}

async function signedIn(req: Request, body: Record<string, unknown>) {
  if (await serverKey(req)) return true;
  const owner = String(body.owner ?? "");
  const token = String(body.token ?? "");
  if ((await ownerPin(req, body)) || (!!token && (await pinSession(token)))) return true;
  if (!owner) return false;
  const { data } = await db.from("irun_settings").select("value").eq("key", "owner_key").maybeSingle();
  return !!data?.value && owner === data.value;
}

// ---------------------------------------------------------------- model roster
type Msg = { role: "user" | "assistant"; content: string };
type Lane = { id: string; provider: "pollinations" | "groq" | "free" | "relay" | "claude"; model: string; label: string; family: string; vision?: boolean; shortOnly?: boolean };
type Job = "write" | "sales" | "script" | "caption" | "code" | "plan" | "chat" | "judge" | "vision";

let roster: { at: number; lanes: Lane[]; image: string[]; notes: string[] } | null = null;
let relay: { url: string; token: string } | null = null;

const nice = (id: string) => id.split("/").pop()!.replace(/-instruct.*$|-versatile$|-\d{4}$/, "").replace(/-/g, " ")
  .replace(/\bgpt\b/i, "GPT").replace(/\boss\b/i, "OSS").replace(/\bllama\b/i, "Llama").replace(/\bkimi\b/i, "Kimi")
  .replace(/\bgrok\b/i, "Grok").replace(/\bqwen(\d)/i, "Qwen $1").replace(/\bdeepseek\b/i, "DeepSeek").replace(/\bmistral\b/i, "Mistral")
  .replace(/\bglm\b/i, "GLM").replace(/\bclaude\b/i, "Claude").replace(/\bk2\b/i, "K2");
const familyOf = (id: string) => {
  const s = id.toLowerCase();
  for (const f of ["gpt-oss", "gpt", "grok", "kimi", "deepseek", "mistral", "llama", "qwen", "glm", "claude", "minimax", "nemotron", "gemma"]) if (s.includes(f)) return f;
  return s.split("/")[0];
};

async function discover() {
  if (roster && roster.at > Date.now() - 10 * 60_000) return roster;
  const lanes: Lane[] = [];
  const image: string[] = [];
  const notes: string[] = [];
  if (POLL) {
    try {
      const r = await fetch("https://gen.pollinations.ai/v1/models", { headers: { authorization: `Bearer ${POLL}` }, signal: AbortSignal.timeout(10000) });
      const j = await r.json();
      for (const m of j?.data ?? []) {
        if (m.paid_only || m.community || m?.health?.status === "down") continue;
        const id = String(m.id);
        if (m.category === "text" && (m.output_modalities ?? []).includes("text") && !/guard|audio|midijourney|decision/i.test(id))
          lanes.push({ id: `pollinations:${id}`, provider: "pollinations", model: id, label: m.title || nice(id), family: familyOf(id), vision: (m.input_modalities ?? []).includes("image") });
        if (m.category === "image") image.push(id);
      }
    } catch (e) { notes.push(`pollinations catalog: ${String(e).slice(0, 80)}`); }
  }
  if (GROQ) {
    try {
      const r = await fetch("https://api.groq.com/openai/v1/models", { headers: { authorization: `Bearer ${GROQ}` }, signal: AbortSignal.timeout(10000) });
      const j = await r.json();
      for (const m of j?.data ?? []) {
        const id = String(m.id);
        if (m.active === false || /whisper|tts|guard|playai|orpheus|compound|safeguard|distil|allam/i.test(id)) continue;
        lanes.push({ id: `groq:${id}`, provider: "groq", model: id, label: nice(id), family: familyOf(id), vision: /llama-4|scout|maverick/i.test(id) });
      }
      if (!lanes.some((l) => l.provider === "groq")) notes.push(`groq: no models (HTTP ${r.status})`);
    } catch (e) { notes.push(`groq models: ${String(e).slice(0, 80)}`); }
  }
  lanes.push({ id: "free:openai", provider: "free", model: "openai", label: "GPT-6 Luna (free)", family: "gpt-free" });
  const { data: rs } = await db.from("irun_settings").select("key,value").in("key", ["calltwin_relay_url", "calltwin_relay_token"]);
  const rm = Object.fromEntries((rs ?? []).map((r: any) => [r.key, String(r.value || "")]));
  if (rm.calltwin_relay_url && rm.calltwin_relay_token) {
    relay = { url: rm.calltwin_relay_url.replace(/\/+$/, ""), token: rm.calltwin_relay_token };
    // The CallTwin server's AI provider (GPT-OSS 120B today): short, fast replies only (600 tokens, 15 s).
    lanes.push({ id: "relay:calltwin", provider: "relay", model: "gpt-oss-120b-relay", label: "GPT-OSS 120B (CallTwin)", family: "gpt-oss", shortOnly: true });
  }
  if (CLAUDE_ON && CLAUDE_KEY) for (const m of ["claude-sonnet-4-5", "claude-haiku-4-5"])
    lanes.push({ id: `claude:${m}`, provider: "claude", model: m, label: nice(m), family: "claude" });
  if (!image.length) image.push("sana");
  roster = { at: Date.now(), lanes, image, notes };
  return roster;
}

// Who is best at what. Patterns are tried in order; the first lanes that match are the strongest for that job.
const PREF: Record<Job, RegExp[]> = {
  write:   [/grok-4\.[5-9]/, /gpt-6(\.\d)?-sol/, /kimi-k3/, /claude-sonnet/, /mistral-large/, /gpt-6(\.\d)?-astra/, /deepseek-v4/, /glm-5/, /kimi-k2/, /llama-4-maverick/, /gpt-oss-120b/, /llama-3\.3-70b/, /qwen3/, /^openai$/],
  sales:   [/grok-4\.[5-9]/, /gpt-6(\.\d)?-sol/, /claude-sonnet/, /kimi-k3/, /mistral-large/, /deepseek-v4/, /kimi-k2/, /gpt-oss-120b/, /llama-4-maverick/, /llama-3\.3-70b/, /qwen3/, /^openai$/],
  script:  [/grok-4\.[5-9]/, /gpt-6(\.\d)?-sol/, /kimi-k3/, /claude-sonnet/, /mistral-large/, /glm-5/, /kimi-k2/, /llama-4-maverick/, /gpt-oss-120b/, /llama-3\.3-70b/, /qwen3/, /^openai$/],
  caption: [/grok-4\.[5-9]/, /gpt-6(\.\d)?-sol/, /kimi-k3/, /mistral-large/, /kimi-k2/, /llama-4-maverick/, /llama-3\.3-70b/, /gpt-oss-120b/, /qwen3/, /^openai$/, /relay/],
  code:    [/gpt-5\.3-codex/, /deepseek-v4/, /kimi-k3/, /gpt-6(\.\d)?-astra/, /claude-sonnet/, /glm-5/, /qwen3/, /gpt-oss-120b/, /kimi-k2/, /llama-3\.3-70b/, /^openai$/],
  plan:    [/gpt-6(\.\d)?-astra/, /kimi-k3\.1-pro/, /deepseek-v4/, /claude-sonnet/, /grok-4\.[5-9]/, /kimi-k3/, /gpt-oss-120b/, /qwen3/, /kimi-k2/, /llama-3\.3-70b/, /^openai$/],
  chat:    [/gpt-6(\.\d)?-sol/, /grok-4\.[5-9]/, /claude-sonnet/, /kimi-k3/, /kimi-k2/, /llama-4-maverick/, /gpt-oss-120b/, /llama-3\.3-70b/, /qwen3/, /^openai$/, /relay/],
  judge:   [/gpt-6(\.\d)?-astra/, /kimi-k3\.1-pro/, /claude-sonnet/, /deepseek-v4/, /gpt-oss-120b/, /kimi-k2/, /qwen3-32b/, /llama-3\.3-70b/, /^openai$/],
  vision:  [/gpt-5\.4/, /mistral-large/, /gpt-6/, /llama-4-maverick/, /llama-4-scout/],
};

function rank(lanes: Lane[], job: Job) {
  const out: Lane[] = [];
  for (const re of PREF[job]) for (const l of lanes) if (re.test(l.model) && !out.includes(l)) out.push(l);
  if (job === "vision") return out.filter((l) => l.vision);
  for (const l of lanes) if (!out.includes(l) && !l.shortOnly && !/8b|instant|nano|mini|scout|20b/i.test(l.model)) out.push(l); // the rest of the big models
  for (const l of lanes) if (!out.includes(l)) out.push(l); // small and short-reply lanes, last resort
  return out;
}

// Team: the strongest lanes for the job, one per model family, so the answers really differ.
function team(lanes: Lane[], job: Job, size = 3, max = 3500) {
  const picked: Lane[] = [];
  for (const l of rank(lanes, job)) {
    if ((l.shortOnly && max > 1200) || (down.get(l.id) ?? 0) > Date.now()) continue;
    if (picked.some((p) => p.family === l.family)) continue;
    picked.push(l);
    if (picked.length >= size) break;
  }
  return picked;
}

function classify(system: string, messages: Msg[]): Job {
  if (messages.filter((m) => m.role === "assistant").length >= 1) return "chat";
  const t = (system + "\n" + (messages.at(-1)?.content ?? "")).toLowerCase().slice(0, 6000);
  if (/\b(code|javascript|typescript|python|html|css|function|bug|stack trace|sql|regex|api endpoint)\b/.test(t)) return "code";
  if (/\b(caption|hashtags?)\b/.test(t) && !/\bscript\b/.test(t)) return "caption";
  if (/\b(script|beats?|scenes?|voiceover|reel|shorts|tiktok|trailer|storyboard|episode)\b/.test(t)) return "script";
  if (/\b(cold email|outreach|sales|offer|pitch|close|follow[- ]?up|subject line|lead|proposal|ad copy|landing page)\b/.test(t)) return "sales";
  if (/\b(plan|strategy|analy[sz]e|audit|research|roadmap|forecast|budget|steps|decide)\b/.test(t)) return "plan";
  return "write";
}

// ---------------------------------------------------------------- calling one model
const clean = (t: string) => t.replace(/<think>[\s\S]*?<\/think>/gi, "").replace(/^\s*<think>[\s\S]*$/i, "").trim();
type Out = { text: string; model: string; lane: string; ms: number };
const down = new Map<string, number>(); // lane -> until (rate limited or failing)

async function callLane(l: Lane, system: string, messages: Msg[], max: number, timeoutMs: number): Promise<Out> {
  const t0 = Date.now();
  if ((down.get(l.id) ?? 0) > Date.now()) throw new Error(`${l.label}: cooling down`);
  const signal = AbortSignal.timeout(Math.max(4000, timeoutMs));
  const oai = [{ role: "system", content: system }, ...messages];
  let text = "", model = l.model;
  try {
    if (l.provider === "claude") {
      const r = await fetch("https://api.anthropic.com/v1/messages", {
        method: "POST", signal,
        headers: { "x-api-key": CLAUDE_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json" },
        body: JSON.stringify({ model: l.model, max_tokens: max, system, messages }),
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) { if (r.status === 401 || r.status === 403 || /credit|billing/i.test(j?.error?.message ?? "")) down.set(l.id, Date.now() + 6 * 3600_000); throw new Error(`HTTP ${r.status} ${j?.error?.message ?? ""}`.slice(0, 160)); }
      text = (j.content ?? []).filter((p: any) => p.type === "text").map((p: any) => p.text).join("");
      model = j.model ?? l.model;
    } else if (l.provider === "relay") {
      if (!relay) throw new Error("relay not set");
      const r = await fetch(relay.url + "/chat", {
        method: "POST", signal, headers: { "x-relay-token": relay.token, "Content-Type": "application/json" },
        body: JSON.stringify({ system, messages, max_tokens: 600, timeout_ms: Math.min(timeoutMs - 1500, 15000) }),
      });
      if (!r.ok) { if (r.status === 429) down.set(l.id, Date.now() + 30000); throw new Error(`HTTP ${r.status}`); }
      const j = await r.json().catch(() => ({}));
      text = String(j.text ?? "");
      model = String(j.model ?? l.model);
    } else {
      const url = l.provider === "groq" ? "https://api.groq.com/openai/v1/chat/completions"
        : l.provider === "pollinations" ? "https://gen.pollinations.ai/v1/chat/completions" : "https://text.pollinations.ai/openai";
      const auth = l.provider === "groq" ? GROQ : POLL;
      const payload: Record<string, unknown> = { model: l.model, messages: oai };
      if (l.provider !== "free") payload.max_tokens = Math.min(max, l.provider === "groq" ? 8000 : 16000); // the free writer rejects extra fields
      if (l.provider === "groq" && /qwen3/i.test(l.model)) payload.reasoning_format = "hidden";
      const r = await fetch(url, {
        method: "POST", signal,
        headers: { "content-type": "application/json", ...(auth ? { authorization: `Bearer ${auth}` } : {}) },
        body: JSON.stringify(payload),
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) {
        // The free writer allows one reply every 45 seconds per network and answers 402 when it is busy.
        if (r.status === 429 || (l.provider === "free" && r.status === 402)) down.set(l.id, Date.now() + (l.provider === "free" ? 45000 : 30000));
        else if (r.status === 401 || r.status === 402 || r.status === 403) down.set(l.id, Date.now() + 15 * 60_000);
        else if (l.provider === "free" && r.status === 400) down.set(l.id, Date.now() + 120_000); // the free writer's own model mix-ups
        throw new Error(`HTTP ${r.status} ${String(j?.error?.message ?? j?.error ?? "").slice(0, 120)}`);
      }
      text = String(j?.choices?.[0]?.message?.content ?? "");
      model = String(j?.model ?? l.model);
    }
  } catch (e) {
    throw new Error(`${l.label}: ${e instanceof Error ? e.message : String(e)}`.slice(0, 220));
  }
  text = clean(text);
  if (!text) throw new Error(`${l.label}: empty reply`);
  return { text, model, lane: l.id, ms: Date.now() - t0 };
}

// One lane after another until one answers.
async function firstGood(lanes: Lane[], system: string, messages: Msg[], max: number, until: number, errors: string[]) {
  // Short-reply lanes go last on long jobs: a short answer beats no answer when every other lane is busy.
  const order = max > 1200 ? [...lanes.filter((l) => !l.shortOnly), ...lanes.filter((l) => l.shortOnly)] : lanes;
  for (const l of order) {
    if (Date.now() > until - 5000) { errors.push("out of time"); break; }
    if ((down.get(l.id) ?? 0) > Date.now()) continue;
    try { return await callLane(l, system, messages, max, Math.min(70000, until - Date.now() - 3000)); }
    catch (e) { errors.push(String(e instanceof Error ? e.message : e)); }
  }
  return null;
}

const wantsJson = (system: string, user: string) => /\bjson\b/i.test(system) || /return (only )?json/i.test(user);
const grab = (t: string) => {
  const m = t.match(/\{[\s\S]*\}|\[[\s\S]*\]/);
  if (!m) return null;
  try { JSON.parse(m[0]); return m[0]; } catch { return null; }
};

const JUDGE_SYS = `You are the judge inside iRun Brain, where several top AI models answer the same request and you turn their answers into ONE final answer.
Read the ORIGINAL INSTRUCTIONS and REQUEST, then the numbered CANDIDATE ANSWERS.
Write the single best final answer: keep the strongest ideas, wording and facts from any candidate, fix mistakes, drop anything that breaks the original instructions, and add nothing the instructions forbid.
The final answer must follow the original instructions' output format exactly (if they ask for JSON, output only that JSON; if they ask for a script, output only the script).
Output ONLY the final answer itself. No preamble, no notes about the candidates, no "Final answer:" label.`;

async function judge(lanes: Lane[], system: string, messages: Msg[], answers: Out[], max: number, until: number, errors: string[]) {
  const ask = messages.at(-1)?.content ?? "";
  const user = `ORIGINAL INSTRUCTIONS:\n${system.slice(0, 9000)}\n\nREQUEST:\n${ask.slice(0, 6000)}\n\n` +
    answers.map((a, i) => `CANDIDATE ${i + 1}:\n${a.text.slice(0, 7000)}`).join("\n\n");
  return await firstGood(rank(lanes, "judge"), JUDGE_SYS, [{ role: "user", content: user }], max, until, errors);
}

function logRun(row: Record<string, unknown>) {
  db.from("irun_brain_log").insert(row).then(() => {}, () => {});
}

// ---------------------------------------------------------------- think (text jobs)
async function think(body: Record<string, any>) {
  const t0 = Date.now();
  const until = t0 + 140_000; // inside the edge function's time limit
  const system = String(body.system ?? "").slice(0, 16000);
  const messages: Msg[] = Array.isArray(body.messages) ? body.messages.slice(-12).map((m: any): Msg => ({
    role: m?.role === "assistant" ? "assistant" : "user",
    content: String(m?.content ?? "").slice(0, 12000),
  })).filter((m: Msg) => m.content.trim()) : [];
  while (messages.length && messages[0].role !== "user") messages.shift();
  if (!system || !messages.length) return json({ error: "Add an instruction and a message for the iRun agent." }, 400);
  const max = Math.max(128, Math.min(8000, Math.floor(Number(body.max_tokens) || 3500)));
  const jobs: Job[] = ["write", "sales", "script", "caption", "code", "plan", "chat"];
  const job: Job = jobs.includes(body.job) ? body.job : classify(system, messages);
  const mode = body.team === false || (job === "chat" && body.team !== true) ? "solo" : "team";
  const { lanes } = await discover();
  const errors: string[] = [];
  const needJson = wantsJson(system, messages.at(-1)?.content ?? "");
  // iRun Human Writer: strip AI tells from every answer (send humanize:false to get the raw model text).
  const human = (t: string) => (body.humanize === false ? t : humanizeAnswer(t, job));

  if (mode === "solo") {
    const out = await firstGood(rank(lanes, job), system, messages, max, until, errors);
    logRun({ job, mode, winner: out?.lane ?? null, lanes: [out?.lane].filter(Boolean), ms: Date.now() - t0, ok: !!out, errors: errors.slice(0, 6) });
    if (!out) return json({ error: "iRun Brain is busy right now. Try again in a minute.", detail: errors.join(" | ").slice(0, 400), retryable: true }, 503);
    return json({ text: human(out.text), model: out.model, job, mode, team: [{ lane: out.lane, model: out.model, ok: true, ms: out.ms }], ms: Date.now() - t0 });
  }

  // Team: the best models for this job answer at the same time.
  const crew = team(lanes, job, Math.max(2, Math.min(4, Number(body.size) || 3)), max);
  const settled = await Promise.allSettled(crew.map((l) => callLane(l, system, messages, max, Math.min(60000, until - Date.now() - 45000))));
  const answers: Out[] = [];
  const report: Record<string, unknown>[] = settled.map((s, i) => {
    if (s.status === "fulfilled") { answers.push(s.value); return { lane: crew[i].id, label: crew[i].label, model: s.value.model, ok: true, ms: s.value.ms }; }
    errors.push(String(s.reason?.message ?? s.reason));
    return { lane: crew[i].id, label: crew[i].label, model: crew[i].model, ok: false, error: String(s.reason?.message ?? s.reason).slice(0, 160) };
  });
  // Nobody on the team answered: walk the rest of the roster one by one.
  if (!answers.length) {
    const rest = rank(lanes, job).filter((l) => !crew.includes(l));
    const out = await firstGood(rest, system, messages, max, until, errors);
    if (out) { answers.push(out); report.push({ lane: out.lane, label: out.lane, model: out.model, ok: true, ms: out.ms }); }
  }
  if (!answers.length) {
    logRun({ job, mode, winner: null, lanes: crew.map((l) => l.id), ms: Date.now() - t0, ok: false, errors: errors.slice(0, 6) });
    return json({ error: "iRun Brain is busy right now. Try again in a minute.", detail: errors.join(" | ").slice(0, 400), retryable: true, team: report }, 503);
  }

  let final = answers[0], judged: { lane: string; model: string; ms: number } | null = null;
  if (answers.length > 1) {
    const j = await judge(lanes, system, messages, answers, max, until, errors);
    if (j) {
      if (!needJson || grab(j.text)) { final = { ...j }; judged = { lane: j.lane, model: j.model, ms: j.ms }; }
      else errors.push("judge broke the JSON format; kept the best candidate");
    }
    if (!judged && needJson) final = answers.find((a) => grab(a.text)) ?? answers[0];
  }
  logRun({ job, mode, winner: judged ? `judge:${judged.lane}` : final.lane, lanes: report.map((r) => r.lane), ms: Date.now() - t0, ok: true, errors: errors.slice(0, 6) });
  return json({
    text: human(final.text), model: judged ? `iRun Brain (${answers.length} models + judge)` : final.model, job, mode, team: report, judge: judged,
    ...(body.show_work ? { answers: answers.map((a) => ({ lane: a.lane, model: a.model, text: a.text })) } : {}),
    ms: Date.now() - t0,
  });
}

// ---------------------------------------------------------------- images
async function store(bytes: Uint8Array, type: string) {
  const ext = type.includes("png") ? "png" : type.includes("webp") ? "webp" : "jpg";
  const path = `brain/${new Date().toISOString().slice(0, 10)}/${crypto.randomUUID()}.${ext}`;
  const { error } = await db.storage.from(BUCKET).upload(path, bytes, { contentType: type, upsert: false });
  if (error) throw new Error(`storage: ${error.message}`);
  return db.storage.from(BUCKET).getPublicUrl(path).data.publicUrl;
}

async function oneImage(model: string, prompt: string, w: number, h: number, seed: number) {
  const q = new URLSearchParams({ model, width: String(w), height: String(h), seed: String(seed), nologo: "true", private: "true" });
  const keyed = !!POLL && model !== "sana";
  const url = keyed ? `https://gen.pollinations.ai/image/${encodeURIComponent(prompt)}?${q}` : `https://image.pollinations.ai/prompt/${encodeURIComponent(prompt)}?${q}`;
  const t0 = Date.now();
  const r = await fetch(url, { headers: keyed ? { authorization: `Bearer ${POLL}` } : {}, signal: AbortSignal.timeout(80000) });
  const type = r.headers.get("content-type") ?? "";
  if (!r.ok || !type.startsWith("image/")) throw new Error(`${model}: HTTP ${r.status} ${type}`.slice(0, 120));
  const bytes = new Uint8Array(await r.arrayBuffer());
  if (bytes.length < 5000) throw new Error(`${model}: image too small`);
  return { url: await store(bytes, type), model, ms: Date.now() - t0 };
}

const IMG_PREF = [/flux\.2-flex/, /mai-image-2\.7$/, /flux\.1\.1-pro/, /z-image-turbo/, /mai-image-2\.6$/, /flux\.1-schnell/, /sana/];

async function images(body: Record<string, any>) {
  const t0 = Date.now();
  const until = t0 + 140_000;
  const ask = String(body.prompt ?? "").trim().slice(0, 1500);
  if (!ask) return json({ error: "Describe the image." }, 400);
  const w = Math.max(256, Math.min(1536, Number(body.width) || 1024));
  const h = Math.max(256, Math.min(1920, Number(body.height) || 1024));
  const n = Math.max(1, Math.min(4, Number(body.n) || 3));
  const { lanes, image } = await discover();
  const errors: string[] = [];
  // 1. The writing team turns the idea into a precise art-director prompt.
  let prompt = ask;
  if (!body.raw) {
    const p = await firstGood(rank(lanes, "write"), "You are an art director. Rewrite the user's idea as ONE vivid, specific image-generation prompt (subject, setting, light, lens, mood, style), under 70 words. Photoreal unless the idea says otherwise. No text, letters or logos in the image unless the idea asks for them. Output only the prompt.",
      [{ role: "user", content: ask }], 300, t0 + 35_000, errors);
    if (p) prompt = p.text.replace(/^["'\s]+|["'\s]+$/g, "").slice(0, 900);
  }
  // 2. The best image models each paint it.
  const models: string[] = [];
  for (const re of IMG_PREF) for (const m of image) if (re.test(m) && !models.includes(m)) models.push(m);
  if (!models.length) models.push("sana");
  const plan = Array.from({ length: n }, (_, i) => models[i % models.length]);
  const base = Math.floor(Math.random() * 1e6);
  const got = await Promise.allSettled(plan.map((m, i) => oneImage(m, prompt, w, h, base + i * 7)));
  const out = got.flatMap((g) => g.status === "fulfilled" ? [g.value] : (errors.push(String(g.reason?.message ?? g.reason)), []));
  if (!out.length) return json({ error: "The image models are busy. Try again in a minute.", detail: errors.join(" | ").slice(0, 300), retryable: true }, 503);
  // 3. A vision model picks the strongest picture when one is available.
  let best = 0, why = "", judgedBy = "";
  const eye = rank(lanes, "vision")[0];
  if (eye && out.length > 1 && Date.now() < until - 25000) {
    try {
      const content: any[] = [{ type: "text", text: `Brief: ${ask}\nWhich image best fits the brief and looks most professional and real (no warped faces, hands or text)? Reply only JSON {"best": <1-based number>, "why": "<one sentence>"}` },
        ...out.map((o) => ({ type: "image_url", image_url: { url: o.url } }))];
      const url = eye.provider === "groq" ? "https://api.groq.com/openai/v1/chat/completions" : "https://gen.pollinations.ai/v1/chat/completions";
      const r = await fetch(url, { method: "POST", signal: AbortSignal.timeout(30000), headers: { "content-type": "application/json", authorization: `Bearer ${eye.provider === "groq" ? GROQ : POLL}` },
        body: JSON.stringify({ model: eye.model, max_tokens: 200, messages: [{ role: "user", content }] }) });
      const j = await r.json();
      const g = grab(String(j?.choices?.[0]?.message?.content ?? ""));
      if (g) { const v = JSON.parse(g); best = Math.max(0, Math.min(out.length - 1, Number(v.best) - 1)) || 0; why = String(v.why ?? "").slice(0, 200); judgedBy = eye.label; }
      else errors.push(`vision judge: HTTP ${r.status}`);
    } catch (e) { errors.push(`vision judge: ${String(e).slice(0, 80)}`); }
  }
  logRun({ job: "image", mode: out.length > 1 ? "team" : "solo", winner: out[best]?.model, lanes: plan, ms: Date.now() - t0, ok: true, errors: errors.slice(0, 6) });
  return json({ images: out, best, why, judge: judgedBy || null, prompt, ms: Date.now() - t0 });
}

// ---------------------------------------------------------------- status
async function status() {
  const r = await discover();
  const jobs: Job[] = ["write", "sales", "script", "caption", "code", "plan", "chat", "judge"];
  const routes = Object.fromEntries(jobs.map((j) => [j, {
    team: team(r.lanes, j, 3, j === "caption" || j === "chat" ? 600 : 3500).map((l) => l.label),
    order: rank(r.lanes, j).slice(0, 6).map((l) => l.label),
  }]));
  const imgs: string[] = [];
  for (const re of IMG_PREF) for (const m of r.image) if (re.test(m) && !imgs.includes(m)) imgs.push(m);
  const { data: recent } = await db.from("irun_brain_log").select("job,mode,winner,ms,ok,created_at").order("created_at", { ascending: false }).limit(12);
  return json({
    brain: "iRun Brain",
    lanes: r.lanes.map((l) => ({ id: l.id, label: l.label, provider: l.provider, family: l.family, vision: !!l.vision })),
    image_models: imgs,
    routes,
    providers: { pollinations_catalog: !!POLL, groq: !!GROQ, free_writer: true, relay: !!relay, claude: CLAUDE_ON && !!CLAUDE_KEY },
    recent: recent ?? [],
    notes: r.notes,
  });
}

// ---------------------------------------------------------------- server
Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response(null, { headers: cors });
  if (req.method !== "POST") return json({ error: "Use POST." }, 405);
  try {
    const body = await req.json().catch(() => ({}));
    if (body.a === "status") return await status();
    if (!(await signedIn(req, body))) return json({ error: "Sign in to iRun before using its AI agents. Tap Owner login and enter your PIN." }, 401);
    if (body.a === "image") return await images(body);
    if (body.a === "ig_report") { // iRun Instagram Agents: the Monday report (best times, audit, profile, plan, reply drafts)
      const { data } = await db.from("irun_settings").select("value").eq("key", "ig_agents_report").maybeSingle();
      let report = null;
      try { report = data?.value ? JSON.parse(data.value) : null; } catch { report = null; }
      return json({ report });
    }
    return await think(body);
  } catch (error) {
    console.error("iRun Brain error", error);
    return json({ error: error instanceof Error ? error.message : "iRun AI request failed." }, 500);
  }
});
