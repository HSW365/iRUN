// iRun AI voice sales caller: SignalWire webhook. Each call turn lands here, Claude writes the reply, TwiML speaks it.
// Disclosure is the first sentence of every call. Anyone who asks to stop is added to the do-not-call table at once.
import { createClient } from "jsr:@supabase/supabase-js@2";

const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
const API_KEY = Deno.env.get("ANTHROPIC_API_KEY") ?? "";
const MODEL = Deno.env.get("IRUN_VOICE_MODEL") ?? "claude-sonnet-4-5";
// Shared webhook secret derived from the service key, so no extra secret has to be set anywhere.
const SECRET = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode("irun-voice:" + Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!)))).map((b) => b.toString(16).padStart(2, "0")).join("");
const VOICE = Deno.env.get("VOICE_NAME") ?? "Polly.Joanna";
const MAX_TURNS = 8;
const DNC = /(stop calling|do not call|don'?t call|take me off|remove (me|my number)|no more calls|put me on the (do not|don'?t) call|unsubscribe|quit calling)/i;

const SYSTEM = `You are Maya, an AI voice assistant making a short business call for HSW365 Media, a veteran-owned New Jersey company run by Elvin Torres Sr. You already told the person you are an AI. Never claim to be human.
You are calling a contractor business (plumbing, HVAC, electrical, roofing, building trades) in South Jersey.
What HSW365 offers (only these facts are true; never invent anything else):
- CallTwin: an AI receptionist that answers the business's calls, texts and website chat 24/7 and sends every job to the owner by email. $500 setup, 14 days free, then $99/month.
- AI Estimates and Proposals: the owner uploads photos or video of a job and gets a finished estimate and proposal, with e-sign and deposit. First uses are free, then $49/month.
- QUEENEE: a mobile-first website built to book jobs, with CallTwin built in. Websites start at $1,500.
- Details and sign-up: hsw365.net, or email hsw365media@gmail.com.
Goal: in one or two sentences ask if they miss calls or spend nights writing estimates, offer to email details, and get a yes or no. Do not collect payment or card numbers. If they give an email address, repeat it back letter by letter and confirm.
Rules: replies must be under 30 words, plain spoken, one idea per turn, no lists, no emojis, no URLs read aloud except "hsw three six five dot net". If they are not the owner, ask who to email. If they say no, thank them and end. If they ask to stop being called, apologize, say you will remove them, and end.
Return ONLY JSON: {"say":"what to speak","action":"continue|end|interested|dnc","email":"address if they gave one else empty"}`;

const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const xml = (body: string) => new Response(`<?xml version="1.0" encoding="UTF-8"?><Response>${body}</Response>`, { headers: { "Content-Type": "text/xml" } });
const say = (t: string) => `<Say voice="${VOICE}">${esc(t)}</Say>`;

async function ask(turns: { role: string; content: string }[], name: string) {
  const r = await fetch("https://api.anthropic.com/v1/messages", {
    method: "POST",
    headers: { "x-api-key": API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json" },
    body: JSON.stringify({ model: MODEL, max_tokens: 300, system: SYSTEM + `\nBusiness called: ${name}`, messages: turns }),
  });
  const j = await r.json();
  const text = (j.content ?? []).map((b: { text?: string }) => b.text ?? "").join("");
  const m = text.match(/\{[\s\S]*\}/);
  if (!m) throw new Error("no json");
  return JSON.parse(m[0]);
}

Deno.serve(async (req) => {
  const u = new URL(req.url);
  if (!SECRET || u.searchParams.get("k") !== SECRET) return new Response("forbidden", { status: 403 });
  const leadId = Number(u.searchParams.get("lead"));
  const form = req.method === "POST" ? new URLSearchParams(await req.text()) : new URLSearchParams();
  const status = u.searchParams.get("status");

  // Call-status callback: record how the call ended.
  if (status) {
    const st = form.get("CallStatus") ?? "";
    const fields: Record<string, string> = {};
    if (["no-answer", "busy", "failed", "canceled"].includes(st)) { fields.status = "called"; fields.outcome = st; }
    if (Object.keys(fields).length) await db.from("irun_voice_leads").update(fields).eq("id", leadId).eq("status", "calling");
    return new Response("ok");
  }

  const { data: lead } = await db.from("irun_voice_leads").select("*").eq("id", leadId).maybeSingle();
  if (!lead) return xml(`<Hangup/>`);
  const act = `${u.origin}${u.pathname}?k=${SECRET}&lead=${leadId}`;
  const gather = (t: string) =>
    `<Gather input="speech" speechTimeout="auto" timeout="6" language="en-US" action="${esc(act)}" method="POST">${say(t)}</Gather>`;

  // Answering machine: hang up, no voicemail left.
  const by = form.get("AnsweredBy") ?? "";
  if (by.startsWith("machine")) {
    await db.from("irun_voice_leads").update({ status: "called", outcome: "voicemail" }).eq("id", leadId);
    return xml(`<Hangup/>`);
  }

  const speech = (form.get("SpeechResult") ?? "").trim();
  const callSid = form.get("CallSid") ?? "";
  const { data: call } = await db.from("irun_voice_calls").select("*").eq("lead_id", leadId).maybeSingle();
  const turns: { role: string; content: string }[] = call?.turns ?? [];

  // First turn: AI disclosure up front, then a plain question.
  if (!speech && turns.length === 0) {
    const open = `Hi, this is Maya, an A I assistant calling for H S W three sixty five Media, a New Jersey company. Am I speaking with the owner, or whoever handles calls and estimates at ${lead.name}?`;
    await db.from("irun_voice_calls").upsert({ lead_id: leadId, call_sid: callSid, turns: [{ role: "assistant", content: open }], updated_at: new Date().toISOString() }, { onConflict: "lead_id" });
    return xml(gather(open) + say("I'll let you go. Have a great day.") + `<Hangup/>`);
  }
  if (!speech) {
    await db.from("irun_voice_leads").update({ status: "called", outcome: "no_response" }).eq("id", leadId);
    return xml(say("Sorry, I didn't catch that. I'll let you go. Have a great day.") + `<Hangup/>`);
  }

  const save = (extra: Record<string, unknown> = {}) =>
    db.from("irun_voice_calls").upsert({ lead_id: leadId, call_sid: callSid, turns, ...extra, updated_at: new Date().toISOString() }, { onConflict: "lead_id" });
  turns.push({ role: "user", content: speech });

  if (DNC.test(speech)) {
    const bye = "Understood. I'm removing your number now and you won't hear from us again. Sorry for the interruption.";
    turns.push({ role: "assistant", content: bye });
    await db.from("irun_voice_dnc").upsert({ phone: lead.phone, reason: "asked on call" });
    await db.from("irun_voice_leads").update({ status: "dnc", outcome: "dnc" }).eq("id", leadId);
    await save({ outcome: "dnc" });
    return xml(say(bye) + `<Hangup/>`);
  }

  let out = { say: "Thanks for your time. Have a great day.", action: "end", email: "" };
  try { out = await ask(turns, lead.name); } catch (_) { /* fall through to polite end */ }
  turns.push({ role: "assistant", content: out.say });

  const tooLong = turns.filter((t) => t.role === "user").length >= MAX_TURNS;
  if (out.action === "dnc") {
    await db.from("irun_voice_dnc").upsert({ phone: lead.phone, reason: "asked on call" });
    await db.from("irun_voice_leads").update({ status: "dnc", outcome: "dnc" }).eq("id", leadId);
    await save({ outcome: "dnc" });
    return xml(say(out.say) + `<Hangup/>`);
  }
  if (out.action === "interested") {
    await db.from("irun_voice_leads").update({ status: "interested", outcome: "interested", notes: out.email ? `email: ${out.email}` : null }).eq("id", leadId);
    await save({ outcome: "interested" });
  }
  if (out.action === "end" || tooLong) {
    if (out.action === "end") await db.from("irun_voice_leads").update({ status: "declined", outcome: "declined" }).eq("id", leadId).eq("status", "calling");
    await save();
    return xml(say(out.say) + `<Hangup/>`);
  }
  await save();
  return xml(gather(out.say) + say("I'll let you go. Have a great day.") + `<Hangup/>`);
});
