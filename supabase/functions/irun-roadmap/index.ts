// iRun Growth Roadmap: saves the lead from roadmap.html after the stage quiz.
// The quiz runs in the browser; this only stores who asked and where they are stuck.
import { createClient } from "npm:@supabase/supabase-js@2";

const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
const cors = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
  "Access-Control-Allow-Headers": "content-type, authorization, apikey, x-client-info",
};
const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { ...cors, "Content-Type": "application/json" } });
const BOTTLENECKS = ["visibility", "leads", "quotes", "follow", "systems", "owner"];

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response(null, { headers: cors });
  if (req.method !== "POST") return json({ error: "Use POST." }, 405);
  try {
    const b = await req.json();
    const s = (v: unknown, n: number) => String(v ?? "").trim().slice(0, n);
    const name = s(b.name, 120), email = s(b.email, 200).toLowerCase();
    const stage = Number(b.stage);
    if (!name) return json({ error: "Add your name." }, 400);
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(email)) return json({ error: "Enter a real email address." }, 400);
    if (!Number.isInteger(stage) || stage < 1 || stage > 6) return json({ error: "Finish the quiz first." }, 400);
    if (s(b.website, 50)) return json({ ok: true }); // bot trap field
    const bottleneck = BOTTLENECKS.includes(String(b.bottleneck)) ? String(b.bottleneck) : null;
    const answers: Record<string, string> = {};
    if (b.answers && typeof b.answers === "object") {
      for (const [k, v] of Object.entries(b.answers).slice(0, 12)) answers[s(k, 20)] = s(v, 60);
    }
    const ip = (req.headers.get("x-forwarded-for") ?? "").split(",")[0].trim();
    const since = new Date(Date.now() - 86400000).toISOString();
    const count = async (col?: string, val?: string) => {
      let q = db.from("irun_roadmap_leads").select("id", { count: "exact", head: true }).gte("created_at", since);
      if (col) q = q.eq(col, val!);
      const { count: n, error } = await q;
      if (error) throw new Error("The roadmap is not available right now.");
      return n ?? 0;
    };
    if ((await count()) >= 2000 || (ip && (await count("ip", ip)) >= 10)) return json({ error: "Too many requests today. Try again tomorrow." }, 429);
    if ((await count("email", email)) >= 1) return json({ ok: true, again: true });
    const { error } = await db.from("irun_roadmap_leads").insert({
      name, email, business: s(b.business, 160) || null, phone: s(b.phone, 40) || null,
      stage, bottleneck, answers, source: s(b.source, 80) || null, ip,
    });
    if (error) throw new Error("We could not save that. Try again.");
    return json({ ok: true });
  } catch (e) {
    return json({ error: e instanceof Error ? e.message : "Something went wrong." }, 400);
  }
});
