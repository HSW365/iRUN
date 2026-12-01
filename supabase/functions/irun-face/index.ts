// iRun Talking Faces: sell video packs (paid by Zelle, confirmed by the owner) and queue renders.
// Sale is open only when irun_settings has face_pack_cents and face_pack_videos. The owner key orders free.
// JWT verification is off: customers prove access with their pack id + key.
import { createClient } from "jsr:@supabase/supabase-js@2";

const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
const cors = { "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "content-type, authorization, apikey, x-client-info", "Access-Control-Allow-Methods": "POST, OPTIONS" };
const json = (b: unknown, s = 200) => new Response(JSON.stringify(b), { status: s, headers: { ...cors, "Content-Type": "application/json" } });
const clean = (s: unknown, n: number) => String(s ?? "").replace(/[\u0000-\u001f]/g, " ").trim().slice(0, n);
const PHOTO: Record<string, string> = { "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp" };
const MAX_WORDS = 60;

async function setting(key: string) {
  const { data } = await db.from("irun_settings").select("value").eq("key", key).maybeSingle();
  return (data?.value as string | undefined) ?? null;
}
async function offer() {
  const [cents, videos, phone, email, name] = await Promise.all(
    ["face_pack_cents", "face_pack_videos", "zelle_phone", "zelle_email", "zelle_name"].map(setting));
  const c = Number(cents), v = Number(videos);
  return { open: c > 0 && v > 0 && !!(phone || email), cents: c || null, videos: v || null, zelle: { phone, email, name } };
}
async function isOwnerKey(k: unknown) {
  const real = await setting("owner_key");
  return !!real && typeof k === "string" && k === real;
}
async function pack(p: unknown, k: unknown) {
  if (typeof p !== "string" || !/^[0-9a-f-]{36}$/.test(p)) return null;
  const { data } = await db.from("irun_face_packs").select("*").eq("id", p).maybeSingle();
  return data && data.key === k ? data : null;
}
async function used(id: string) {
  const { count } = await db.from("irun_face_jobs").select("id", { count: "exact", head: true }).eq("pack_id", id).neq("status", "failed");
  return count ?? 0;
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors });
  if (req.method !== "POST") return json({ error: "Method not allowed" }, 405);
  const b = await req.json().catch(() => ({}));

  if (b.a === "info") return json(await offer());

  if (b.a === "order") {
    const owner = await isOwnerKey(b.owner);
    const o = await offer();
    if (!o.open && !owner) return json({ error: "Orders open soon." }, 403);
    const name = clean(b.name, 80), email = clean(b.email, 254).toLowerCase();
    if (name.length < 2) return json({ error: "Enter your name." }, 400);
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) return json({ error: "Enter a valid email." }, 400);
    const ref = "FACE-" + crypto.randomUUID().slice(0, 8).toUpperCase();
    const { data, error } = await db.from("irun_face_packs").insert({
      name, email, ref, videos: owner ? 100 : o.videos, amount_cents: owner ? 0 : o.cents,
      status: owner ? "paid" : "pending", paid_at: owner ? new Date().toISOString() : null,
    }).select("id,key").single();
    if (error) return json({ error: "Could not start the order. Try again." }, 500);
    return json({ p: data.id, k: data.key });
  }

  if (b.a === "admin" || b.a === "confirm" || b.a === "reject") {
    if (!(await isOwnerKey(b.owner))) return json({ error: "Wrong key." }, 401);
    if (b.a !== "admin") {
      await db.from("irun_face_packs").update(b.a === "confirm" ? { status: "paid", paid_at: new Date().toISOString() } : { status: "rejected" })
        .eq("id", String(b.p)).in("status", ["pending", "sent"]);
    }
    const { data } = await db.from("irun_face_packs").select("id,name,email,videos,amount_cents,ref,status,created_at")
      .order("created_at", { ascending: false }).limit(100);
    return json({ packs: data ?? [] });
  }

  const c = await pack(b.p, b.k);
  if (!c) return json({ error: "This link is not valid." }, 401);

  if (b.a === "view") {
    const { data: jobs } = await db.from("irun_face_jobs").select("id,status,video_url,error,created_at,script")
      .eq("pack_id", c.id).order("created_at", { ascending: false }).limit(50);
    const o = await offer();
    return json({ pack: { videos: c.videos, left: Math.max(0, c.videos - await used(c.id)), status: c.status, cents: c.amount_cents, ref: c.ref },
      zelle: c.status === "paid" ? null : o.zelle, jobs: jobs ?? [] });
  }

  if (b.a === "sent") {
    await db.from("irun_face_packs").update({ status: "sent" }).eq("id", c.id).eq("status", "pending");
    return json({ ok: true });
  }

  if (c.status !== "paid") return json({ error: "Your payment is not confirmed yet." }, 402);

  if (b.a === "upload") {
    const ext = PHOTO[String(b.type)];
    if (!ext) return json({ error: "Use a JPG, PNG or WEBP photo." }, 400);
    if (!(Number(b.size) > 0 && Number(b.size) <= 15 * 1048576)) return json({ error: "That photo is too big (15 MB max)." }, 400);
    const path = `face/${c.id}/${crypto.randomUUID()}.${ext}`;
    const { data, error } = await db.storage.from("irun-video").createSignedUploadUrl(path);
    if (error || !data) return json({ error: "Upload failed. Try again." }, 500);
    return json({ path, url: data.signedUrl });
  }

  if (b.a === "create") {
    if (c.videos - await used(c.id) <= 0) return json({ error: "You've used every video in this pack." }, 402);
    const script = String(b.script ?? "").split(/(?<=[.!?])\s+|\n+/).map((s) => clean(s, 200)).filter(Boolean).slice(0, 8);
    const words = script.join(" ").split(/\s+/).filter(Boolean).length;
    if (words < 5 || words > MAX_WORDS) return json({ error: `Write 5 to ${MAX_WORDS} words. You have ${words}.` }, 400);
    const photo = String(b.photo_path ?? "");
    if (photo && !new RegExp(`^face/${c.id}/[0-9a-f-]{36}\\.(jpg|png|webp)$`).test(photo)) return json({ error: "Upload your photo again." }, 400);
    if (photo && b.consent !== true) return json({ error: "Confirm the photo is you, or someone who gave permission." }, 400);
    const prompt = clean(b.face_prompt, 200);
    if (!photo && prompt.length < 5) return json({ error: "Upload a photo or describe the AI face you want." }, 400);
    const link = clean(b.link, 300);
    if (link && !/^https:\/\/[^\s]+\.[^\s]+$/.test(link)) return json({ error: "The link must start with https://" }, 400);
    const accent = /^#[0-9a-fA-F]{6}$/.test(String(b.accent)) ? String(b.accent) : "#22d3ee";
    const { error } = await db.from("irun_face_jobs").insert({ pack_id: c.id, script, face_prompt: photo ? null : prompt,
      photo_path: photo || null, consent: !!photo, brand: clean(b.brand, 28) || null, accent, link: link || null });
    if (error) return json({ error: "Could not queue the video. Try again." }, 500);
    return json({ ok: true });
  }
  return json({ error: "Unknown action" }, 400);
});
