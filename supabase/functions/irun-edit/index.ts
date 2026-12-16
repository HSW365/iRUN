// iRun Edit Studio API. Owner only: an Owner PIN session (owner-login.js) or the owner key.
// The GitHub runner (engine/edit_jobs.py + engine/editor.py) does the rendering; this only stores media, queues and reports.
import { createClient } from "jsr:@supabase/supabase-js@2";

const URL_ = Deno.env.get("SUPABASE_URL")!;
const db = createClient(URL_, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
const cors = { "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "content-type, authorization, apikey, x-client-info", "Access-Control-Allow-Methods": "POST, OPTIONS" };
const json = (b: unknown, s = 200) => new Response(JSON.stringify(b), { status: s, headers: { ...cors, "Content-Type": "application/json" } });
const clean = (s: unknown, n: number) => String(s ?? "").replace(/[\u0000-\u001f]/g, " ").trim().slice(0, n);
const BUCKET = "irun-edit";
const MEDIA: Record<string, string> = {
  "video/mp4": "mp4", "video/quicktime": "mov", "video/webm": "webm", "video/x-matroska": "mkv", "video/x-m4v": "m4v",
  "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp",
  "audio/mpeg": "mp3", "audio/mp3": "mp3", "audio/wav": "wav", "audio/x-wav": "wav", "audio/wave": "wav",
  "audio/mp4": "m4a", "audio/x-m4a": "m4a", "audio/m4a": "m4a", "audio/aac": "aac", "audio/ogg": "ogg",
};
const UPLOAD_RE = /^edit\/[0-9a-f-]{36}\.(mp4|mov|m4v|webm|mkv|jpg|jpeg|png|webp|mp3|wav|m4a|aac|ogg)$/;
const LIST = "id,title,status,pct,progress,outputs,error,created_at,updated_at";
const LIMITS = { clips: 60, titles: 30, audio: 8 };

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
async function isOwner(b: any) {
  if (typeof b.token === "string" && b.token && (await pinSession(b.token))) return true;
  if (typeof b.owner !== "string" || !b.owner) return false;
  const { data } = await db.from("irun_settings").select("value").eq("key", "owner_key").maybeSingle();
  return !!data?.value && b.owner === data.value;
}
const now = () => new Date().toISOString();

// A source is either the owner's own upload (edit/<uuid>.<ext>), media this project already hosts, or (clips only)
// a motion graphic template that the runner draws itself.
const MOTION_RE = /^motion:(ring|counter|growth|calendar|hub|fromto|statement|reveal|cta|bars)$/;  // rendered by engine/motion.py
function okSrc(s: unknown, clip = false) {
  const v = String(s ?? "");
  if (UPLOAD_RE.test(v)) return true;
  if (clip && MOTION_RE.test(v)) return true;
  try {
    const u = new URL(v);
    if (u.protocol !== "https:") return false;
    if (u.host === new URL(URL_).host && u.pathname.startsWith("/storage/v1/object/public/")) return true;
    return u.host === "hsw365.github.io" && u.pathname.startsWith("/iRUN/");
  } catch { return false; }
}

function checkSpec(spec: any): string | null {
  if (!spec || typeof spec !== "object") return "The timeline is empty.";
  const clips = Array.isArray(spec.clips) ? spec.clips : [];
  if (!clips.length) return "Add at least one clip to the timeline.";
  if (clips.length > LIMITS.clips) return `Keep it to ${LIMITS.clips} clips per render.`;
  if (Array.isArray(spec.titles) && spec.titles.length > LIMITS.titles) return `Keep it to ${LIMITS.titles} titles.`;
  if (Array.isArray(spec.audio) && spec.audio.length > LIMITS.audio) return `Keep it to ${LIMITS.audio} audio tracks.`;
  for (const c of clips) if (!okSrc(c?.src, true)) return "One clip isn't in your media bin anymore. Re-add it.";
  for (const a of spec.audio ?? []) if (!okSrc(a?.src)) return "One audio track isn't in your media bin anymore. Re-add it.";
  const ex = Array.isArray(spec.exports) ? spec.exports : [];
  if (!ex.length) return "Pick at least one export size.";
  if (JSON.stringify(spec).length > 200_000) return "This timeline is too big for one render.";
  return null;
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors });
  if (req.method !== "POST") return json({ error: "Method not allowed" }, 405);
  const b = await req.json().catch(() => ({}));
  if (!(await isOwner(b))) return json({ error: "Sign in with your owner PIN first." }, 401);

  if (b.a === "list") {
    const { data } = await db.from("irun_edit_jobs").select(LIST).order("created_at", { ascending: false }).limit(30);
    return json({ jobs: data ?? [] });
  }

  // Finished renders from the other iRun studios, ready to drop on the timeline.
  if (b.a === "library") {
    const items: any[] = [];
    // Owner renders only (members' Video Studio jobs are theirs, so they never show here).
    const [books, ads, edits] = await Promise.all([
      db.from("irun_book_jobs").select("title,videos,updated_at").order("updated_at", { ascending: false }).limit(20),
      db.from("irun_ad_creatives").select("style,format,media_url,poster_url,updated_at").eq("kind", "video").eq("status", "ready").order("updated_at", { ascending: false }).limit(30),
      db.from("irun_edit_jobs").select("title,outputs,updated_at").eq("status", "done").order("updated_at", { ascending: false }).limit(20),
    ]);
    for (const j of books.data ?? []) for (const v of (j.videos ?? []) as any[]) {
      if (v?.url) items.push({ studio: "Book to Movie", name: `${j.title}: Ep ${v.n} ${v.title ?? ""}`.trim(), url: v.url, kind: "video", aspect: v.aspect, seconds: v.seconds ?? null, at: v.at ?? j.updated_at });
    }
    for (const v of ads.data ?? []) if (v.media_url) items.push({ studio: "Ad Maker", name: `${v.style ?? "Ad"} ${v.format ?? ""}`.trim(), url: v.media_url, poster: v.poster_url, kind: "video", aspect: v.format, at: v.updated_at });
    for (const j of edits.data ?? []) for (const o of (j.outputs ?? []) as any[]) {
      if (o?.url) items.push({ studio: "Edit Studio", name: `${j.title} (${o.aspect})`, url: o.url, kind: "video", aspect: o.aspect, seconds: o.seconds ?? null, at: o.at ?? j.updated_at });
    }
    items.sort((x, y) => String(y.at ?? "").localeCompare(String(x.at ?? "")));
    return json({ items: items.filter((i) => okSrc(i.url)).slice(0, 120) });
  }

  if (b.a === "upload") {
    const ext = MEDIA[String(b.type)];
    if (!ext) return json({ error: "Use a video (MP4, MOV, WEBM), a photo (JPG, PNG, WEBP) or audio (MP3, WAV, M4A)." }, 400);
    if (!(Number(b.size) > 0 && Number(b.size) <= 500 * 1048576)) return json({ error: "That file is too big (500 MB max)." }, 400);
    const path = `edit/${crypto.randomUUID()}.${ext}`;
    const { data, error } = await db.storage.from(BUCKET).createSignedUploadUrl(path);
    if (error || !data) return json({ error: "Upload failed. Try again." }, 500);
    return json({ path, url: data.signedUrl });
  }

  // Short-lived read links so the editor can preview the owner's private uploads.
  if (b.a === "sign") {
    const paths = (Array.isArray(b.paths) ? b.paths : []).map(String).filter((p: string) => UPLOAD_RE.test(p)).slice(0, 80);
    if (!paths.length) return json({ urls: {} });
    const { data } = await db.storage.from(BUCKET).createSignedUrls(paths, 3 * 3600);
    const urls: Record<string, string> = {};
    for (const d of data ?? []) if (d.path && d.signedUrl) urls[d.path] = d.signedUrl;
    return json({ urls });
  }

  if (b.a === "create") {
    const title = clean(b.title, 80) || "iRun edit";
    const bad = checkSpec(b.spec);
    if (bad) return json({ error: bad }, 400);
    const { count } = await db.from("irun_edit_jobs").select("id", { count: "exact", head: true }).in("status", ["queued", "rendering"]);
    if ((count ?? 0) >= 6) return json({ error: "Six renders are already waiting. Let one finish first." }, 429);
    const { data, error } = await db.from("irun_edit_jobs").insert({
      title, spec: { ...b.spec, title }, status: "queued", pct: 0, progress: "Waiting for the render machine",
    }).select("id").single();
    if (error) return json({ error: "Could not start the render. Try again." }, 500);
    return json({ id: data.id });
  }

  const id = String(b.id ?? "");
  if (!/^[0-9a-f-]{36}$/.test(id)) return json({ error: "Unknown render." }, 400);
  const { data: job } = await db.from("irun_edit_jobs").select("*").eq("id", id).maybeSingle();
  if (!job) return json({ error: "Unknown render." }, 404);

  if (b.a === "view") return json({ job });

  if (b.a === "retry") {
    if (job.status !== "failed") return json({ ok: true });
    await db.from("irun_edit_jobs").update({ status: "queued", pct: 0, error: null, progress: "Waiting for the render machine", updated_at: now() }).eq("id", id);
    return json({ ok: true });
  }

  if (b.a === "delete") {
    if (job.status === "rendering") return json({ error: "Wait for this render to finish." }, 409);
    await db.from("irun_edit_jobs").delete().eq("id", id);
    return json({ ok: true });
  }
  return json({ error: "Unknown action" }, 400);
});
