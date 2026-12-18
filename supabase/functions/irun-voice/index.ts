// iRun Calls: AI voice sales agent (Bird-style) on the owner's SignalWire line.
// SignalWire carries the call; this function runs the conversation, logs every turn and scores the lead.
//   Webhook  (SignalWire LaML): ?k=<secret>&lead=<id>[&status=1]
//   Owner API (calls.html):     POST JSON { a: state|calls|set|add|dnc } with the owner PIN token
//   Health:                     GET ?health=1  -> which AI brain is live (no secrets)
// Guardrails: the AI says it is an AI in its first sentence; "stop" puts the number on irun_voice_dnc for good;
// answering machines get a hang-up; no payment details are ever asked for.
import { createClient } from "jsr:@supabase/supabase-js@2";

const SERVICE = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
const db = createClient(Deno.env.get("SUPABASE_URL")!, SERVICE, { auth: { persistSession: false } });
// Shared webhook secret derived from the service key (engine/voicecall.py derives the same one).
const SECRET = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode("irun-voice:" + SERVICE))))
  .map((b) => b.toString(16).padStart(2, "0")).join("");
const VOICE = Deno.env.get("VOICE_NAME") ?? "Polly.Joanna-Neural";
const GROQ = Deno.env.get("GROQ_API_KEY") ?? "";
const ANTHROPIC = Deno.env.get("ANTHROPIC_API_KEY") ?? "";
const MAX_TURNS = 10;
const DNC = /(stop calling|do not call|don'?t call|take me off|remove (me|my number|us)|no more calls|(do not|don'?t) call list|unsubscribe|quit calling|never call)/i;

const cors = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type, x-hsw-owner",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
};
const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { ...cors, "Content-Type": "application/json" } });
const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const xml = (body: string) => new Response(`<?xml version="1.0" encoding="UTF-8"?><Response>${body}</Response>`, { headers: { "Content-Type": "text/xml" } });
const say = (t: string) => `<Say voice="${VOICE}">${esc(t)}</Say>`;
// CallTwin's server lends its AI provider through its relay (same token iRun already uses for mail).
let relayCache: { url: string; token: string; at: number } | null = null;
async function relay() {
  if (!relayCache || Date.now() - relayCache.at > 600_000) {
    const { data } = await db.from("irun_settings").select("key,value").in("key", ["calltwin_relay_url", "calltwin_relay_token"]);
    const m = Object.fromEntries((data ?? []).map((r: any) => [r.key, String(r.value || "")]));
    relayCache = { url: (m.calltwin_relay_url || "").replace(/\/+$/, ""), token: m.calltwin_relay_token || "", at: Date.now() };
  }
  return relayCache.url && relayCache.token ? relayCache : null;
}
const brain = async () => ((await relay()) ? "calltwin-ai" : GROQ ? "groq" : ANTHROPIC ? "anthropic" : "script");

type Turn = { role: string; content: string };
type Out = { say: string; action: string; contact?: string; email?: string; callback?: string; summary?: string };

/* ---------------- the sales agent ---------------- */

// Inbound leads (source "inbound"): people who asked HSW365 Media for help on an agency page and agreed to a call.
// Queued by the Sales Desk (sales-desk function) only when the owner switches "AI callback" on.
function inboundSystem(lead: Record<string, any>) {
  const asked = String(lead.notes || "").match(/Asked about: (.+)$/)?.[1] ?? "our AI services";
  return `You are Maya, an AI sales assistant for Elvin Torres at HSW365 Media, a New Jersey AI agency. You are calling back ${lead.contact || "the owner"} at "${lead.name}", who just asked about ${asked} on the HSW365 Media website and agreed to be called. You already said you are an AI. Everything you write is spoken aloud.

HOW TO TALK
- One or two short sentences per reply, under 35 words. Plain spoken English. No lists, symbols, emojis or web addresses.
- Warm, upbeat, quick. You are an AI: if asked, say so plainly. Never claim to be a person.

YOUR GOAL: qualify and book.
- Ask what made them reach out today and what they most want fixed (missed calls, more customers, more content, a new website).
- Ask roughly how many customers or jobs they handle a month, and who decides on spending.
- Then offer a free 20 minute call with Elvin. Get the best day and time for Elvin to call, and confirm their first name. Tell them a booking link is also in their email.
- Only these prices may be mentioned if asked: AI Front Office 997 a month, Autopilot from 797 a month, websites from 1,500, CallTwin AI receptionist 99 a month plus 500 setup. Never invent prices, discounts or guarantees. Never take payment or ask for card or bank details.
- If they ask to stop or not be called: apologize, confirm, action "dnc".

OUTPUT: reply with ONLY a JSON object:
{"say": "what you speak next", "action": "continue | interested | callback | end | dnc", "contact": "first name if known", "email": "email if given", "callback": "best time for Elvin to call", "summary": "one line: their need, size and timing"}
Use "interested" once you have a time for Elvin's call, and make "say" the goodbye. Use "end" for a polite goodbye with no interest.`;
}

function system(lead: Record<string, any>) {
  if (lead.source === "inbound") return inboundSystem(lead);
  return `You are Maya, an AI sales assistant calling on behalf of Elvin Torres at HSW365 Media, a New Jersey company. You are on a live outbound phone call to "${lead.name}", a ${lead.category || "contractor"} business${lead.city ? " in " + lead.city : ""}. You already told them you are an AI. Everything you write is spoken aloud.

HOW TO TALK
- One or two short sentences per reply, under 35 words. Plain spoken English. No lists, symbols, emojis or web addresses, except "H S W three six five dot net".
- Warm, confident, respectful of their time. Contractors are busy: get to the point.
- You are an AI. If asked, say so plainly. Never claim to be a person.
${lead.notes ? `- Note: ${lead.notes}` : ""}

WHAT YOU SELL: SECURED365 cyber security (only these facts; never invent prices, guarantees or features)
- SECURED365 Guard, 9.99: 24/7 AI threat monitoring, phishing and scam link blocking, dark web exposure alerts, a monthly security report, email support.
- SECURED365 Shield Pro, 29.99, built for small businesses: everything in Guard plus automatic intrusion blocking, identity theft monitoring, an incident response playbook and 24/7 priority human support.
- SECURED365 Fortress Elite, 99.99, for full company protection: everything in Shield Pro plus a dedicated security analyst team, network-wide threat hunting, a custom incident response plan and coverage for many devices and users.
- Say prices as "9.99", "29.99", "99.99". Never say "a month" or "per year": the store sells them as one-time purchases.
Lead with the pain: scam emails and hacked accounts hit small businesses every day, and one bad click can cost them jobs, money or customer data. SECURED365 watches the business 24/7.

YOUR GOAL
Get the owner or decision maker interested in a short SECURED365 demo call with Elvin. When they show interest: get their first name, the best time for Elvin to call them back, and optionally an email to send details. Then thank them and wrap up.
- If you reach a receptionist or the owner is not available: ask for the owner's first name and the best time to reach them, then thank them. That is action "callback".
- If they object (busy, already have IT or antivirus, too expensive), answer once briefly, then ask if a 10 minute demo would be worth it. If still no, thank them politely and end.
- Never ask for card numbers, bank details, passwords or any payment. Never take an order on this call.
- If they ask to stop, not be called, or be removed: apologize, confirm they will not be called again, action "dnc".

OUTPUT: reply with ONLY a JSON object, no other text:
{"say": "what you speak next", "action": "continue | interested | callback | end | dnc", "contact": "their first name if known", "email": "email if they gave one", "callback": "best time to call back if given", "summary": "one line on how the call is going"}
Use "interested" only once you have their name and a callback time (or they explicitly asked to be called or emailed), and make "say" the goodbye. Use "end" for a polite goodbye with no interest.`;
}

function parse(t: string): Out | null {
  const m = t.match(/\{[\s\S]*\}/);
  if (!m) return null;
  try {
    const o = JSON.parse(m[0]);
    const s = String(o.say ?? "").replace(/https?:\/\/\S+/g, "our website").replace(/[*_#`]/g, "").trim();
    if (!s) return null;
    const action = ["continue", "interested", "callback", "end", "dnc"].includes(o.action) ? o.action : "continue";
    const c = (v: unknown, n: number) => String(v ?? "").trim().slice(0, n);
    return { say: s.slice(0, 400), action, contact: c(o.contact, 60), email: c(o.email, 120), callback: c(o.callback, 120), summary: c(o.summary, 300) };
  } catch { return null; }
}

async function ai(lead: Record<string, any>, turns: Turn[]): Promise<{ out: Out; by: string } | null> {
  const sys = system(lead);
  const msgs = turns.map((t) => ({ role: t.role === "assistant" ? "assistant" : "user", content: t.content }));
  const rl = await relay();
  if (rl) {
    try {
      const r = await fetch(rl.url + "/chat", {
        method: "POST", signal: AbortSignal.timeout(7000),
        headers: { "x-relay-token": rl.token, "Content-Type": "application/json" },
        body: JSON.stringify({ system: sys, messages: msgs, max_tokens: 300, timeout_ms: 6500 }),
      });
      if (r.ok) { const o = parse((await r.json()).text ?? ""); if (o) return { out: o, by: "calltwin-ai" }; }
      else console.log("relay chat", r.status);
    } catch (e) { console.log("relay chat", String(e).slice(0, 80)); }
  }
  if (GROQ) {
    try {
      const r = await fetch("https://api.groq.com/openai/v1/chat/completions", {
        method: "POST", signal: AbortSignal.timeout(6000),
        headers: { Authorization: `Bearer ${GROQ}`, "Content-Type": "application/json" },
        body: JSON.stringify({ model: Deno.env.get("VOICE_GROQ_MODEL") ?? "llama-3.3-70b-versatile", temperature: 0.5, max_tokens: 260,
          response_format: { type: "json_object" }, messages: [{ role: "system", content: sys }, ...msgs] }),
      });
      if (r.ok) { const o = parse((await r.json()).choices?.[0]?.message?.content ?? ""); if (o) return { out: o, by: "groq" }; }
      else console.log("groq", r.status);
    } catch (e) { console.log("groq", String(e).slice(0, 80)); }
  }
  if (ANTHROPIC) {
    try {
      // Anthropic needs the conversation to start with a user turn.
      const am = msgs[0]?.role === "assistant" ? [{ role: "user", content: "(call connected)" }, ...msgs] : msgs;
      const r = await fetch("https://api.anthropic.com/v1/messages", {
        method: "POST", signal: AbortSignal.timeout(7000),
        headers: { "x-api-key": ANTHROPIC, "anthropic-version": "2023-06-01", "content-type": "application/json" },
        body: JSON.stringify({ model: Deno.env.get("VOICE_ANTHROPIC_MODEL") ?? "claude-haiku-4-5", max_tokens: 260, system: sys, messages: am }),
      });
      if (r.ok) { const o = parse(((await r.json()).content ?? []).map((b: any) => b.text ?? "").join("")); if (o) return { out: o, by: "anthropic" }; }
      else console.log("anthropic", r.status);
    } catch (e) { console.log("anthropic", String(e).slice(0, 80)); }
  }
  return null;
}

// Scripted fallback (SECURED365 pitch): a short, honest conversation when no AI provider answers in time.
function script(turns: Turn[]): Out {
  const last = turns[turns.length - 1]?.content ?? "";
  const prior = [...turns].reverse().find((t) => t.role === "assistant")?.content ?? "";
  const r = (s: string, action = "continue", extra: Partial<Out> = {}) => ({ say: s, action, ...extra });
  if (/best time|first name/i.test(prior) && last.length > 1)
    return r("Perfect, thank you. Elvin will call you then. Have a great day.", /owner's first name/i.test(prior) ? "callback" : "interested", { callback: last.slice(0, 120), summary: "Gave a callback time: " + last.slice(0, 100) });
  if (/\b(not interested|no thanks|no thank you|not now|we'?re good|all set|goodbye|bye|wrong number)\b/i.test(last) || /^\s*(no|nope|nah)\b[.!]?\s*$/i.test(last))
    return r("No problem at all. Thanks for your time, and have a great day.", "end");
  if (/\b(not (here|in|available)|out on a job|out right now|he'?s out|she'?s out|call back|in a meeting)\b/i.test(last))
    return r("No problem. What's the owner's first name, and when is a good time for Elvin to call back?");
  if (/\b(price|pricing|cost|how much)\b/i.test(last))
    return r("SECURED365 Guard is 9.99, Shield Pro for small businesses is 29.99, and Fortress Elite for full company protection is 99.99. Would a quick demo with Elvin be worth it? What's the best time to reach you?");
  if (/\b(what is this|who is this|what'?s this about|what do you (want|sell))\b/i.test(last))
    return r("I'm an AI calling for HSW365 Media. We protect small businesses from hackers and scam emails with SECURED365. Would a quick demo with Elvin be worth 10 minutes?");
  if (/\b(yes|yeah|sure|okay|ok|interested|demo|sounds good|tell me more|speaking|this is|that'?s me|owner)\b/i.test(last))
    return /demo/i.test(prior)
      ? r("Great. What's your first name, and the best time for Elvin to call you?")
      : r("Thanks. Scam emails and hacked accounts hit small businesses every day. SECURED365 watches your business 24/7 with AI, blocks scam links, and alerts you if your information shows up on the dark web. Would a 10 minute demo with Elvin be worth it?");
  return r("Got it. Would a quick 10 minute demo with Elvin be worth it to see how SECURED365 protects your business?");
}

/* ---------------- owner API ---------------- */

const OWNER_PIN_URL = "https://lsxdlmrjrcivxwgfkpop.supabase.co/functions/v1/owner-pin";
const ownerSeen = new Map<string, number>();
async function isOwner(req: Request, b: Record<string, unknown>) {
  const t = String(req.headers.get("x-hsw-owner") || b.owner_token || "").trim();
  if (!t || t.length > 512) return false;
  if ((ownerSeen.get(t) ?? 0) > Date.now()) return true;
  try {
    const r = await fetch(OWNER_PIN_URL, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ a: "verify", token: t }), signal: AbortSignal.timeout(8000) });
    if ((await r.json().catch(() => null))?.ok === true) { ownerSeen.set(t, Date.now() + 300_000); return true; }
  } catch (_) { /* not verified */ }
  return false;
}

const e164 = (raw: unknown) => {
  let d = String(raw || "").replace(/\D/g, "");
  if (d.length === 11 && d[0] === "1") d = d.slice(1);
  return d.length === 10 && /^[2-9]\d{2}[2-9]/.test(d) ? "+1" + d : null;
};

async function ownerApi(req: Request) {
  const b = await req.json().catch(() => ({})) as Record<string, any>;
  if (!(await isOwner(req, b))) return json({ error: "Sign in with your owner PIN." }, 401);
  const a = String(b.a || "state");
  if (a === "state") {
    const { data: s } = await db.from("irun_settings").select("key,value").in("key", ["voice_live", "voice_scope"]);
    const set = Object.fromEntries((s ?? []).map((r: any) => [r.key, r.value]));
    const { data: leads } = await db.from("irun_voice_leads")
      .select("id,name,phone,city,source,status,attempts,line_type,last_called_at,outcome,notes,contact,email,callback,summary")
      .or("source.eq.callsheet,attempts.gt.0").order("priority", { ascending: false }).order("last_called_at", { ascending: false, nullsFirst: false }).limit(400);
    const { count: pool } = await db.from("irun_voice_leads").select("id", { count: "exact", head: true }).eq("status", "new");
    const { count: dnc } = await db.from("irun_voice_dnc").select("phone", { count: "exact", head: true });
    return json({ live: set.voice_live === "on", scope: set.voice_scope || "callsheet", brain: await brain(), from: "+18882067491", leads: leads ?? [], pool: pool ?? 0, dnc: dnc ?? 0 });
  }
  if (a === "calls") {
    const { data } = await db.from("irun_voice_calls").select("turns,outcome,ai,updated_at").eq("lead_id", Number(b.lead)).maybeSingle();
    return json({ call: data });
  }
  if (a === "set") {
    if (b.live === "on" || b.live === "off") await db.from("irun_settings").upsert({ key: "voice_live", value: b.live });
    if (b.scope === "callsheet" || b.scope === "all") await db.from("irun_settings").upsert({ key: "voice_scope", value: b.scope });
    return json({ ok: true });
  }
  if (a === "add") {
    const phone = e164(b.phone), name = String(b.name || "").trim().slice(0, 120);
    if (!phone || !name) return json({ error: "Enter the business name and a 10-digit US number." }, 400);
    const { data: blocked } = await db.from("irun_voice_dnc").select("phone").eq("phone", phone).maybeSingle();
    if (blocked) return json({ error: "That number asked not to be called." }, 400);
    const { error } = await db.from("irun_voice_leads").upsert({ name, phone, source: "callsheet", priority: 10, city: String(b.city || "").slice(0, 60) || null, notes: String(b.notes || "").slice(0, 300) || null }, { onConflict: "phone" });
    return error ? json({ error: "Could not save that number." }, 400) : json({ ok: true });
  }
  if (a === "dnc") {
    const phone = e164(b.phone);
    if (!phone) return json({ error: "Enter a 10-digit US number." }, 400);
    await db.from("irun_voice_dnc").upsert({ phone, reason: "added by owner" });
    await db.from("irun_voice_leads").update({ status: "dnc", outcome: "dnc" }).eq("phone", phone);
    return json({ ok: true });
  }
  return json({ error: "Unknown action." }, 400);
}

/* ---------------- Sales Desk report (inbound leads only) ---------------- */

async function reportInbound(lead: Record<string, any>, outcome: string, extra: Record<string, unknown> = {}) {
  if (lead.source !== "inbound") return;
  try {
    const { data } = await db.from("sales_settings").select("value").eq("key", "hook_secret").maybeSingle();
    const leadId = String(lead.notes || "").match(/Inbound lead ([0-9a-f-]{36})/)?.[1] ?? "";
    await fetch(Deno.env.get("SUPABASE_URL") + "/functions/v1/sales-desk", {
      method: "POST", signal: AbortSignal.timeout(8000), headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ a: "voice", k: data?.value ?? "", lead: leadId, outcome, business: lead.name, ...extra }),
    });
  } catch (e) { console.log("sales-desk report", String(e).slice(0, 80)); }
}

/* ---------------- SignalWire webhook ---------------- */

Deno.serve(async (req) => {
  const u = new URL(req.url);
  if (req.method === "OPTIONS") return new Response(null, { headers: cors });
  if (u.searchParams.get("health")) return json({ ok: true, brain: await brain() });
  if (!u.searchParams.get("k") && req.method === "POST" && (req.headers.get("content-type") || "").includes("json")) return ownerApi(req);
  if (u.searchParams.get("k") !== SECRET) return new Response("forbidden", { status: 403 });

  const leadId = Number(u.searchParams.get("lead"));
  const form = req.method === "POST" ? new URLSearchParams(await req.text()) : new URLSearchParams();

  // Async answering-machine result: mark it; the next turn of that call hangs up.
  if (u.searchParams.get("amd")) {
    if ((form.get("AnsweredBy") ?? "").startsWith("machine") || form.get("AnsweredBy") === "fax")
      await db.from("irun_voice_leads").update({ status: "called", outcome: "voicemail" }).eq("id", leadId).eq("status", "calling");
    return new Response("ok");
  }

  // Call-status callback: record how the call ended.
  if (u.searchParams.get("status")) {
    const st = form.get("CallStatus") ?? "";
    if (["no-answer", "busy", "failed", "canceled"].includes(st))
      await db.from("irun_voice_leads").update({ status: "called", outcome: st }).eq("id", leadId).eq("status", "calling");
    else if (st === "completed")
      await db.from("irun_voice_leads").update({ status: "called", outcome: "hung_up" }).eq("id", leadId).eq("status", "calling");
    return new Response("ok");
  }

  const { data: lead } = await db.from("irun_voice_leads").select("*").eq("id", leadId).maybeSingle();
  if (!lead) return xml(`<Hangup/>`);
  const act = `${u.origin}${u.pathname}?k=${SECRET}&lead=${leadId}`;
  const gather = (t: string) =>
    `<Gather input="speech" speechTimeout="auto" timeout="7" language="en-US" action="${esc(act)}" method="POST">${say(t)}</Gather>`;

  // Answering machine (reported up front, or flagged by the async check): hang up, no voicemail left.
  const by = form.get("AnsweredBy") ?? "";
  if (by.startsWith("machine") || by === "fax" || (lead.status === "called" && lead.outcome === "voicemail")) {
    await db.from("irun_voice_leads").update({ status: "called", outcome: "voicemail" }).eq("id", leadId);
    return xml(`<Hangup/>`);
  }

  const speech = (form.get("SpeechResult") ?? "").trim();
  const callSid = form.get("CallSid") ?? "";
  const { data: call } = await db.from("irun_voice_calls").select("*").eq("lead_id", leadId).maybeSingle();
  // A new call to the same lead (a retry) starts a fresh transcript.
  let turns: Turn[] = call && call.call_sid === callSid ? (call.turns ?? []) : [];
  const save = (extra: Record<string, unknown> = {}) =>
    db.from("irun_voice_calls").upsert({ lead_id: leadId, call_sid: callSid, turns, ...extra, updated_at: new Date().toISOString() }, { onConflict: "lead_id" });

  // First turn: AI disclosure up front, then one plain question.
  if (!speech && turns.length === 0) {
    const ask = String(lead.notes || "").match(/ask for (\w+)/i);
    const open = lead.source === "inbound"
      ? `Hi${lead.contact ? " " + lead.contact : ""}, this is Maya, an A I assistant for H S W three sixty five Media. You just asked us for help on our website, so I'm calling to set you up with Elvin. Do you have a quick minute?`
      : `Hi, this is Maya, an A I assistant calling for H S W three sixty five Media here in New Jersey. Is ${ask ? ask[1] : "the owner"} available? It's about keeping ${lead.name} safe from hackers and scam emails, and it'll take one minute.`;
    turns = [{ role: "assistant", content: open }];
    await save({ ai: await brain(), outcome: null });
    return xml(gather(open) + say("I'll let you go. Have a great day.") + `<Hangup/>`);
  }
  if (!speech) {
    turns.push({ role: "user", content: "(silence)" });
    await save();
    await db.from("irun_voice_leads").update({ status: "called", outcome: "no_response" }).eq("id", leadId).eq("status", "calling");
    return xml(say("Sorry, I didn't catch that. I'll let you go. Have a great day.") + `<Hangup/>`);
  }

  turns.push({ role: "user", content: speech.slice(0, 600) });

  if (DNC.test(speech)) {
    const bye = "Understood. I'm removing your number now and you won't hear from us again. Sorry for the interruption.";
    turns.push({ role: "assistant", content: bye });
    await db.from("irun_voice_dnc").upsert({ phone: lead.phone, reason: "asked on call" });
    await db.from("irun_voice_leads").update({ status: "dnc", outcome: "dnc" }).eq("id", leadId);
    await save({ outcome: "dnc" });
    return xml(say(bye) + `<Hangup/>`);
  }

  const got = await ai(lead, turns);
  const out = got?.out ?? (lead.source === "inbound"
    ? { say: "Thanks. What's the best day and time for Elvin to call you for a free 20 minute walkthrough?", action: turns.filter((t) => t.role === "user").length >= 2 ? "callback" : "continue", callback: speech.slice(0, 120) } as Out
    : script(turns));
  turns.push({ role: "assistant", content: out.say });
  const userTurns = turns.filter((t) => t.role === "user").length;
  const by2 = got?.by ?? "script";

  const fields: Record<string, unknown> = {};
  if (out.contact) fields.contact = out.contact;
  if (out.email && /@/.test(out.email)) fields.email = out.email;
  if (out.callback) fields.callback = out.callback;
  if (out.summary) fields.summary = out.summary;

  if (out.action === "dnc") {
    await db.from("irun_voice_dnc").upsert({ phone: lead.phone, reason: "asked on call" });
    await db.from("irun_voice_leads").update({ ...fields, status: "dnc", outcome: "dnc" }).eq("id", leadId);
    await save({ outcome: "dnc", ai: by2 });
    await reportInbound(lead, "dnc");
    return xml(say(out.say) + `<Hangup/>`);
  }
  if (out.action === "interested" || out.action === "callback") {
    await db.from("irun_voice_leads").update({ ...fields, status: out.action, outcome: out.action }).eq("id", leadId);
    await save({ outcome: out.action, ai: by2 });
    await reportInbound(lead, out.action, { summary: out.summary ?? "", callback: out.callback ?? "" });
    return xml(say(out.say) + `<Hangup/>`);
  }
  if (out.action === "end" || userTurns >= MAX_TURNS) {
    const end = out.action === "end";
    await db.from("irun_voice_leads").update({ ...fields, status: end ? "declined" : "called", outcome: end ? "declined" : "long_call" }).eq("id", leadId);
    await save({ outcome: end ? "declined" : "long_call", ai: by2 });
    await reportInbound(lead, end ? "declined" : "long_call", { summary: out.summary ?? "" });
    return xml(say(end ? out.say : out.say + " Elvin will follow up. Thanks for your time.") + `<Hangup/>`);
  }
  if (Object.keys(fields).length) await db.from("irun_voice_leads").update(fields).eq("id", leadId);
  await save({ ai: by2 });
  return xml(gather(out.say) + say("I'll let you go. Have a great day.") + `<Hangup/>`);
});
