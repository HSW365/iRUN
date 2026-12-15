// iRUN MANGO voice sales webhook. iRUN generates responses locally; SignalWire provides telephone transport.
// Disclosure is the first sentence of every call. Anyone who asks to stop is added to the do-not-call table at once.
import { createClient } from "jsr:@supabase/supabase-js@2";

const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
// Shared webhook secret derived from the service key, so no extra secret has to be set anywhere.
const SECRET = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode("irun-voice:" + Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!)))).map((b) => b.toString(16).padStart(2, "0")).join("");
const VOICE = Deno.env.get("VOICE_NAME") ?? "Polly.Joanna";
const MAX_TURNS = 8;
const DNC = /(stop calling|do not call|don'?t call|take me off|remove (me|my number)|no more calls|put me on the (do not|don'?t) call|unsubscribe|quit calling)/i;

const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const xml = (body: string) => new Response(`<?xml version="1.0" encoding="UTF-8"?><Response>${body}</Response>`, { headers: { "Content-Type": "text/xml" } });
const say = (t: string) => `<Say voice="${VOICE}">${esc(t)}</Say>`;

// No model API, external inference, or additional subscription is required.
// This intentionally bounded conversation flow does not pretend to be a general AI.
function ask(turns: { role: string; content: string }[], _name: string) {
  const last = turns[turns.length - 1]?.content ?? "";
  const prior = [...turns].reverse().find(t => t.role === "assistant")?.content ?? "";
  const reply = (say: string, action = "continue") => ({ say, action, email: "" });
  if (/\b(no thanks|not interested|not now|not a good time|busy|goodbye|bye|wrong number|not the owner|owner isn't here)\b/i.test(last) || /^\s*(no|nope|nah)\s*[.!]?\s*$/i.test(last))
    return reply("Understood. Thank you for your time.", "end");
  if (/\b(human|real person|representative|call me back|demonstration|demo|appointment|interested|send (me|us) (details|information))\b/i.test(last) && !/\b(not interested|don't want|do not want|no demo)\b/i.test(last))
    return reply("Thank you. I'll flag your interest for the HSW365 team to review. You can also visit H S W three six five dot net.", "interested");
  if (/\b(price|pricing|cost|how much|deposit)\b/i.test(last))
    return reply("Our complete enterprise implementation is fifteen thousand dollars, with a seventy-five hundred dollar initial deposit. Individual services vary. Would you like a demonstration?");
  if (/\b(security|cyber|secure)\b/i.test(last))
    return reply("Secure three six five offers cybersecurity services. The team can review your business requirements and explain the scope. Would you like a demonstration?");
  if (/\b(estimate|estimates|proposal|proposals|bid|bids)\b/i.test(last))
    return reply("Our estimates and proposals tools help prepare contractor estimates and proposals. Would you like a demonstration?");
  if (/\b(queenee|website|automation|automate|infrastructure)\b/i.test(last))
    return reply("Queenee helps automate business workflows, and CallTwin helps handle incoming calls. Would you like a demonstration?");
  if (/\b(calltwin|receptionist|missed calls|answer calls)\b/i.test(last))
    return reply("CallTwin is an AI receptionist designed to handle incoming business calls. Would you like a demonstration?");
  if (/would you like a demonstration/i.test(prior) && /^\s*(yes|sure|okay|ok|absolutely|yeah|yep)[.!]?\s*$/i.test(last))
    return reply("Thank you. I'll flag your interest for the HSW365 team to review.", "interested");
  if (/am i speaking with/i.test(prior) && /\b(yes|yeah|owner|speaking|manager|that's me)\b/i.test(last))
    return reply("We offer Queenee business automation and CallTwin AI reception. Would you like a demonstration?");
  return reply("I can explain Queenee, CallTwin, estimates and proposals, or Secure three six five. Which would you like to hear about?");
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
  try { out = ask(turns, lead.name); } catch (_) { /* fall through to polite end */ }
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
    return xml(say(out.say) + `<Hangup/>`);
  }
  if (out.action === "end" || tooLong) {
    if (out.action === "end") await db.from("irun_voice_leads").update({ status: "declined", outcome: "declined" }).eq("id", leadId).eq("status", "calling");
    await save();
    return xml(say(out.say) + `<Hangup/>`);
  }
  await save();
  return xml(gather(out.say) + say("I'll let you go. Have a great day.") + `<Hangup/>`);
});
