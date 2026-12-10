// iRun Book to Movie studio API. Owner only: an Owner PIN session (owner-login.js) or the owner key.
// The GitHub runner (engine/book_jobs.py) does the reading, adapting and filming; this only queues and reports.
import { createClient } from "jsr:@supabase/supabase-js@2";

const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
const cors = { "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "content-type, authorization, apikey, x-client-info", "Access-Control-Allow-Methods": "POST, OPTIONS" };
const json = (b: unknown, s = 200) => new Response(JSON.stringify(b), { status: s, headers: { ...cors, "Content-Type": "application/json" } });
const clean = (s: unknown, n: number) => String(s ?? "").replace(/[\u0000-\u001f]/g, " ").trim().slice(0, n);
const BOOK: Record<string, string> = {
  "application/pdf": "pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
  "application/epub+zip": "epub", "text/plain": "txt", "text/markdown": "md",
};
const ASPECTS = ["9:16", "16:9", "both"];
const SERIES = ["hoodlum-soldier", "hoodstarworld-journey"];
const LIST = "id,title,author,series,chapters,eps,aspect,status,progress,error,render_eps,videos,created_at,updated_at";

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

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors });
  if (req.method !== "POST") return json({ error: "Method not allowed" }, 405);
  const b = await req.json().catch(() => ({}));
  if (!(await isOwner(b))) return json({ error: "Sign in with your owner PIN first." }, 401);

  if (b.a === "list") {
    const { data } = await db.from("irun_book_jobs").select(LIST).order("created_at", { ascending: false }).limit(30);
    return json({ jobs: data ?? [] });
  }

  if (b.a === "upload") {
    const ext = BOOK[String(b.type)] ?? (/\.(pdf|docx|epub|txt|md)$/i.exec(String(b.name ?? ""))?.[1]?.toLowerCase());
    if (!ext) return json({ error: "Upload a PDF, DOCX, EPUB or TXT file." }, 400);
    if (!(Number(b.size) > 0 && Number(b.size) <= 50 * 1048576)) return json({ error: "That file is too big (50 MB max)." }, 400);
    const path = `book/${crypto.randomUUID()}.${ext}`;
    const { data, error } = await db.storage.from("irun-video").createSignedUploadUrl(path);
    if (error || !data) return json({ error: "Upload failed. Try again." }, 500);
    return json({ path, url: data.signedUrl });
  }

  if (b.a === "create") {
    const title = clean(b.title, 80);
    if (!title) return json({ error: "Give the movie a title." }, 400);
    const aspect = ASPECTS.includes(b.aspect) ? b.aspect : "9:16";
    const series = SERIES.includes(b.series) ? b.series : null;
    const file = String(b.file_path ?? "");
    if (!series && !/^book\/[0-9a-f-]{36}\.(pdf|docx|epub|txt|md)$/.test(file)) return json({ error: "Upload your book first." }, 400);
    const chapters = /^(all|[0-9,\- ]{1,60})$/i.test(String(b.chapters ?? "all")) ? String(b.chapters ?? "all").replace(/\s/g, "") || "all" : "all";
    const eps = /^(auto|[1-5])$/.test(String(b.eps ?? "auto")) ? String(b.eps ?? "auto") : "auto";
    const { data, error } = await db.from("irun_book_jobs").insert({
      title, author: clean(b.author, 80) || "Elvin Torres Sr.", file_path: series ? null : file, series, chapters, eps, aspect,
      status: "queued", progress: series ? "Loading the series script" : "Waiting to read your book",
    }).select("id").single();
    if (error) return json({ error: "Could not start. Try again." }, 500);
    return json({ id: data.id });
  }

  const id = String(b.id ?? "");
  if (!/^[0-9a-f-]{36}$/.test(id)) return json({ error: "Unknown movie." }, 400);
  const { data: job } = await db.from("irun_book_jobs").select("*").eq("id", id).maybeSingle();
  if (!job) return json({ error: "Unknown movie." }, 404);

  if (b.a === "view") return json({ job });

  if (b.a === "render") {
    if (!["ready", "render_queued"].includes(job.status)) return json({ error: "The script isn't ready yet." }, 409);
    const have = new Set(((job.plan?.episodes ?? []) as any[]).map((e) => Number(e.n)));
    const eps = (Array.isArray(b.episodes) ? b.episodes : []).map(Number).filter((n: number) => have.has(n)).slice(0, 40);
    if (!eps.length) return json({ error: "Pick at least one episode to film." }, 400);
    const aspect = ASPECTS.includes(b.aspect) ? b.aspect : job.aspect;
    const merged = Array.from(new Set([...(job.render_eps ?? []), ...eps])).sort((x, y) => x - y);
    await db.from("irun_book_jobs").update({ status: "render_queued", render_eps: merged, aspect, updated_at: now(),
      progress: `Filming queued: ${merged.length} episode${merged.length > 1 ? "s" : ""}`, error: null }).eq("id", id);
    return json({ ok: true });
  }

  if (b.a === "retry") {
    if (job.status !== "failed") return json({ ok: true });
    await db.from("irun_book_jobs").update({ status: job.plan ? (job.render_eps?.length ? "render_queued" : "ready") : "queued",
      error: null, updated_at: now() }).eq("id", id);
    return json({ ok: true });
  }

  if (b.a === "delete") {
    if (["adapting", "rendering"].includes(job.status)) return json({ error: "Wait for this step to finish." }, 409);
    if (job.file_path) await db.storage.from("irun-video").remove([job.file_path]);
    await db.from("irun_book_jobs").delete().eq("id", id);
    return json({ ok: true });
  }
  return json({ error: "Unknown action" }, 400);
});
