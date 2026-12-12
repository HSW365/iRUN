// Respect Da Game self-hosting (podcast.html). The owner uploads episodes; released ones feed the public podcast.
//
//   GET  ?a=public                                  -> released episodes (pub_at <= now, audio ready), newest first
//   POST {a:"list", t}                              owner: every episode, scheduled ones included
//   POST {a:"add", t, files:[{name,size,type,duration,title?}], cadence_days?, start_at?}
//                                                   owner: one row + signed upload URL per file; release dates
//                                                   one a week (cadence_days) after the last scheduled episode
//   POST {a:"sign", t, id, part?}                   owner: a fresh signed upload URL for that episode or one piece of it
//   POST {a:"uploaded", t, id, parts?}              owner: the file landed -> ready (in pieces -> processing until joined)
//   POST {a:"update", t, id, title?, notes?, pub_at?, explicit?}   owner edit (title becomes the owner's own)
//   POST {a:"remove", t, id}                        owner: deletes the row and its audio
//   POST {a:"reschedule", t, cadence_days, start_at} owner: re-spaces every unreleased episode, oldest upload first
//
// Owner token = the HSW365 owner PIN session (owner-pin function, localStorage "hsw_owner").
import { createClient } from "npm:@supabase/supabase-js@2";

const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
const BUCKET = "podcast-audio";
const MAX_BYTES = 500 * 1024 * 1024;
const cors = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
};
const json = (b: unknown, s = 200) => new Response(JSON.stringify(b), { status: s, headers: { ...cors, "Content-Type": "application/json" } });

const enc = new TextEncoder();
const fromB64u = (s: string) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((s.length + 3) % 4)), (c) => c.charCodeAt(0));
async function hmac(secret: string, data: string) {
  const k = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return new Uint8Array(await crypto.subtle.sign("HMAC", k, enc.encode(data)));
}
const same = (a: Uint8Array, b: Uint8Array) => a.length === b.length && a.every((x, i) => x === b[i]);
async function isOwner(t: unknown) {
  const [exp, sig] = String(t ?? "").split(".");
  if (!exp || !sig || Number(exp) < Date.now()) return false;
  const { data } = await db.from("owner_pin").select("token_secret").eq("id", 1).maybeSingle();
  if (!data?.token_secret) return false;
  try { return same(fromB64u(sig), await hmac(data.token_secret, exp)); } catch { return false; }
}

// "rdg_ep_104_final.mp3" -> "Ep 104 Final"
function titleFromFile(name: string) {
  let t = name.replace(/\.[a-z0-9]{2,5}$/i, "").replace(/[_]+/g, " ").replace(/\s*[-–]\s*/g, " - ").replace(/\s+/g, " ").trim();
  if (t === t.toLowerCase()) t = t.replace(/\b\w/g, (c) => c.toUpperCase());
  return t.slice(0, 140) || "New episode";
}
const slug = (s: string) => s.toLowerCase().replace(/\.[a-z0-9]{2,5}$/, "").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60) || "episode";
const extOf = (n: string) => (n.match(/\.([a-z0-9]{2,5})$/i)?.[1] || "mp3").toLowerCase();

// Next Monday 10:00 New York time (15:00 UTC in winter, 14:00 in summer), at least `minDays` from now.
function nextMonday10(from: Date) {
  const d = new Date(from.getTime());
  for (let i = 0; i < 14; i++) {
    const c = new Date(d.getTime() + i * 86400000);
    const ny = new Date(c.toLocaleString("en-US", { timeZone: "America/New_York" }));
    if (ny.getDay() === 1) {
      const off = c.getTime() - ny.getTime(); // UTC minus NY wall clock
      const wall = new Date(ny.getFullYear(), ny.getMonth(), ny.getDate(), 10, 0, 0);
      const utc = new Date(wall.getTime() + off);
      if (utc.getTime() > from.getTime()) return utc;
    }
  }
  return new Date(from.getTime() + 7 * 86400000);
}

async function lastScheduled() {
  const { data } = await db.from("rdg_episodes").select("pub_at").order("pub_at", { ascending: false }).limit(1);
  return data?.[0]?.pub_at ? new Date(data[0].pub_at) : null;
}

const PUBLIC_COLS = "guid,title,notes,audio_url,mime,bytes,duration_sec,pub_at,explicit";

async function add(b: any) {
  const files = Array.isArray(b.files) ? b.files.slice(0, 200) : [];
  if (!files.length) return json({ error: "Pick at least one audio file." }, 400);
  const cadence = Math.min(30, Math.max(0, Number(b.cadence_days ?? 7)));
  const now = new Date();
  let next: Date;
  const last = await lastScheduled();
  if (b.start_at) next = new Date(b.start_at);
  else if (last && last > now) next = new Date(last.getTime() + cadence * 86400000);
  else next = nextMonday10(now);
  if (isNaN(next.getTime())) next = nextMonday10(now);
  const out = [];
  for (const f of files) {
    const name = String(f.name ?? "episode.mp3").slice(0, 200);
    const size = Number(f.size ?? 0);
    if (size > MAX_BYTES) { out.push({ name, error: "Over 500 MB. Export it as an MP3 first." }); continue; }
    const id = crypto.randomUUID();
    const path = `respect-da-game/${id}/${slug(name)}.${extOf(name)}`;
    const { data: up, error: e1 } = await db.storage.from(BUCKET).createSignedUploadUrl(path);
    if (e1 || !up) { out.push({ name, error: e1?.message || "Couldn't start the upload." }); continue; }
    const row = {
      id, file_name: name, audio_path: path,
      audio_url: db.storage.from(BUCKET).getPublicUrl(path).data.publicUrl,
      mime: String(f.type || "audio/mpeg").slice(0, 40), bytes: size,
      duration_sec: Math.round(Number(f.duration) || 0),
      title: String(f.title || titleFromFile(name)).slice(0, 200),
      title_source: f.title ? "owner" : "file", pub_at: next.toISOString(), status: "uploading",
    };
    const { error: e2 } = await db.from("rdg_episodes").insert(row);
    if (e2) { out.push({ name, error: e2.message }); continue; }
    out.push({ name, id, title: row.title, pub_at: row.pub_at, upload_url: up.signedUrl, token: up.token, path });
    next = new Date(next.getTime() + cadence * 86400000);
  }
  return json({ files: out });
}

async function update(b: any) {
  const id = String(b.id ?? "");
  const patch: Record<string, unknown> = { updated_at: new Date().toISOString() };
  if (typeof b.title === "string" && b.title.trim()) { patch.title = b.title.trim().slice(0, 200); patch.title_source = "owner"; }
  if (typeof b.notes === "string") patch.notes = b.notes.slice(0, 4000);
  if (typeof b.explicit === "boolean") patch.explicit = b.explicit;
  if (b.pub_at) { const d = new Date(b.pub_at); if (isNaN(d.getTime())) return json({ error: "That date doesn't look right." }, 400); patch.pub_at = d.toISOString(); }
  const { data, error } = await db.from("rdg_episodes").update(patch).eq("id", id).select().maybeSingle();
  if (error || !data) return json({ error: error?.message || "Episode not found." }, 404);
  return json({ ok: true, episode: data });
}

async function remove(b: any) {
  const id = String(b.id ?? "");
  const { data } = await db.from("rdg_episodes").select("audio_path").eq("id", id).maybeSingle();
  if (!data) return json({ error: "Episode not found." }, 404);
  const dir = data.audio_path.split("/").slice(0, -1).join("/");
  const { data: objs } = await db.storage.from(BUCKET).list(dir, { limit: 100 });
  await db.storage.from(BUCKET).remove([data.audio_path, ...(objs ?? []).map((o) => `${dir}/${o.name}`)]);
  await db.from("rdg_episodes").delete().eq("id", id);
  return json({ ok: true });
}

async function reschedule(b: any) {
  const cadence = Math.min(30, Math.max(1, Number(b.cadence_days ?? 7)));
  let next = b.start_at ? new Date(b.start_at) : nextMonday10(new Date());
  if (isNaN(next.getTime())) return json({ error: "That start date doesn't look right." }, 400);
  const { data } = await db.from("rdg_episodes").select("id").gt("pub_at", new Date().toISOString()).order("created_at", { ascending: true });
  for (const r of data ?? []) {
    await db.from("rdg_episodes").update({ pub_at: next.toISOString(), updated_at: new Date().toISOString() }).eq("id", r.id);
    next = new Date(next.getTime() + cadence * 86400000);
  }
  return json({ ok: true, count: (data ?? []).length });
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors });
  const url = new URL(req.url);
  try {
    if (req.method === "GET" && url.searchParams.get("a") === "public") {
      const { data, error } = await db.from("rdg_episodes").select(PUBLIC_COLS)
        .lte("pub_at", new Date().toISOString()).eq("status", "ready").order("pub_at", { ascending: false }).limit(500);
      if (error) return json({ error: error.message }, 500);
      return new Response(JSON.stringify({ episodes: data ?? [] }), { headers: { ...cors, "Content-Type": "application/json", "Cache-Control": "public, max-age=300" } });
    }
    if (req.method !== "POST") return json({ error: "Method not allowed" }, 405);
    const b = await req.json().catch(() => ({}));
    if (!(await isOwner(b.t))) return json({ error: "Sign in with your owner PIN first." }, 401);
    if (b.a === "list") {
      const { data, error } = await db.from("rdg_episodes")
        .select("id,file_name,title,notes,title_source,pub_at,status,ai_status,ai_error,bytes,duration_sec,audio_url,explicit,created_at,parts")
        .order("pub_at", { ascending: true }).limit(1000);
      if (error) return json({ error: error.message }, 500);
      return json({ episodes: data ?? [], now: new Date().toISOString() });
    }
    if (b.a === "add") return await add(b);
    if (b.a === "sign") {
      const { data } = await db.from("rdg_episodes").select("audio_path").eq("id", String(b.id ?? "")).maybeSingle();
      if (!data) return json({ error: "Episode not found." }, 404);
      // Big files go up in pieces (the storage server takes about 50 MB per object); the prep job joins them.
      const part = Number.isInteger(b.part) && b.part >= 0 && b.part < 40 ? `.part${String(b.part).padStart(2, "0")}` : "";
      const { data: up, error } = await db.storage.from(BUCKET).createSignedUploadUrl(data.audio_path + part, { upsert: true });
      return error || !up ? json({ error: error?.message || "Couldn't start the upload." }, 500) : json({ upload_url: up.signedUrl });
    }
    if (b.a === "uploaded") {
      const parts = Number.isInteger(b.parts) && b.parts > 0 && b.parts <= 40 ? b.parts : 0;
      const { error } = await db.from("rdg_episodes").update({ status: parts ? "processing" : "ready", parts, ai_status: "todo",
        updated_at: new Date().toISOString() }).eq("id", String(b.id ?? ""));
      return error ? json({ error: error.message }, 500) : json({ ok: true });
    }
    if (b.a === "update") return await update(b);
    if (b.a === "remove") return await remove(b);
    if (b.a === "reschedule") return await reschedule(b);
    return json({ error: "Unknown action." }, 400);
  } catch (e) {
    return json({ error: String(e instanceof Error ? e.message : e) }, 500);
  }
});
