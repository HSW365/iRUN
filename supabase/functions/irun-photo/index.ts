// iRun Photoshoot: sell photo packs (paid by Zelle, confirmed by the owner) and queue renders.
// Sale is open only when irun_settings has photo_pack_cents and photo_pack_photos. The owner key orders free.
// JWT verification is off: customers prove access with their pack id + key.
import { createClient } from "jsr:@supabase/supabase-js@2";

const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
const cors = { "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "content-type, authorization, apikey, x-client-info", "Access-Control-Allow-Methods": "POST, OPTIONS" };
const json = (b: unknown, s = 200) => new Response(JSON.stringify(b), { status: s, headers: { ...cors, "Content-Type": "application/json" } });
const clean = (s: unknown, n: number) => String(s ?? "").replace(/[\u0000-\u001f]/g, " ").trim().slice(0, n);
const PHOTO: Record<string, string> = { "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp" };
const MODES = ["headshot","outfit","background","hairstyle","retouch","holiday","custom"];

async function setting(key: string) {
  const { data } = await db.from("irun_settings").select("value").eq("key", key).maybeSingle();
  return (data?.value as string | undefined) ?? null;
}
async function offer() {
  const [cents, photos, phone, email, name] = await Promise.all(
    ["photo_pack_cents", "photo_pack_photos", "zelle_phone", "zelle_email", "zelle_name"].map(setting));
  const c = Number(cents), v = Number(photos);
  return { open: c > 0 && v > 0 && !!(phone || email), cents: c || null, photos: v || null, zelle: { phone, email, name } };
}
async function isOwnerKey(k: unknown) {
  const real = await setting("owner_key");
  return !!real && typeof k === "string" && k === real;
}
async function pack(p: unknown, k: unknown) {
  if (typeof p !== "string" || !/^[0-9a-f-]{36}$/.test(p)) return null;
  const { data } = await db.from("irun_photo_packs").select("*").eq("id", p).maybeSingle();
  return data && data.key === k ? data : null;
}
async function used(id: string) {
  const { count } = await db.from("irun_photo_jobs").select("id", { count: "exact", head: true }).eq("pack_id", id).neq("status", "failed");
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
    const ref = "PHOTO-" + crypto.randomUUID().slice(0, 8).toUpperCase();
    const { data, error } = await db.from("irun_photo_packs").insert({
      name, email, ref, photos: owner ? 500 : o.photos, amount_cents: owner ? 0 : o.cents,
      status: owner ? "paid" : "pending", paid_at: owner ? new Date().toISOString() : null,
    }).select("id,key").single();
    if (error) return json({ error: "Could not start the order. Try again." }, 500);
    return json({ p: data.id, k: data.key });
  }

  if (b.a === "admin" || b.a === "confirm" || b.a === "reject") {
    if (!(await isOwnerKey(b.owner))) return json({ error: "Wrong key." }, 401);
    if (b.a !== "admin") {
      await db.from("irun_photo_packs").update(b.a === "confirm" ? { status: "paid", paid_at: new Date().toISOString() } : { status: "rejected" })
        .eq("id", String(b.p)).in("status", ["pending", "sent"]);
    }
    const { data } = await db.from("irun_photo_packs").select("id,name,email,photos,amount_cents,ref,status,created_at")
      .order("created_at", { ascending: false }).limit(100);
    return json({ packs: data ?? [] });
  }

  const c = await pack(b.p, b.k);
  if (!c) return json({ error: "This link is not valid." }, 401);

  if (b.a === "view") {
    const { data: jobs } = await db.from("irun_photo_jobs").select("id,status,result_urls,error,created_at,mode,choice")
      .eq("pack_id", c.id).order("created_at", { ascending: false }).limit(50);
    const o = await offer();
    return json({ pack: { photos: c.photos, left: Math.max(0, c.photos - await used(c.id)), status: c.status, cents: c.amount_cents, ref: c.ref },
      zelle: c.status === "paid" ? null : o.zelle, jobs: jobs ?? [] });
  }

  if (b.a === "sent") {
    await db.from("irun_photo_packs").update({ status: "sent" }).eq("id", c.id).eq("status", "pending");
    return json({ ok: true });
  }

  if (c.status !== "paid") return json({ error: "Your payment is not confirmed yet." }, 402);

  if (b.a === "upload") {
    const ext = PHOTO[String(b.type)];
    if (!ext) return json({ error: "Use a JPG, PNG or WEBP photo." }, 400);
    if (!(Number(b.size) > 0 && Number(b.size) <= 15 * 1048576)) return json({ error: "That photo is too big (15 MB max)." }, 400);
    const path = `photo/${c.id}/${crypto.randomUUID()}.${ext}`;
    const { data, error } = await db.storage.from("irun-video").createSignedUploadUrl(path);
    if (error || !data) return json({ error: "Upload failed. Try again." }, 500);
    return json({ path, url: data.signedUrl });
  }

  if (b.a === "create") {
    if (c.photos - await used(c.id) <= 0) return json({ error: "You've used every photo in this pack." }, 402);
    const mode = String(b.mode ?? "");
    if (!MODES.includes(mode)) return json({ error: "Pick what you want done." }, 400);
    const photo = String(b.photo_path ?? "");
    if (!new RegExp(`^photo/${c.id}/[0-9a-f-]{36}\\.(jpg|png|webp)$`).test(photo)) return json({ error: "Upload your photo first." }, 400);
    if (b.consent !== true) return json({ error: "Confirm the photo is you, or someone who gave permission." }, 400);
    const choice = clean(b.choice, 120);
    if (mode === "custom" && choice.length < 5) return json({ error: "Describe the change you want." }, 400);
    const { error } = await db.from("irun_photo_jobs").insert({ pack_id: c.id, mode, choice: choice || null, photo_path: photo, consent: true });
    if (error) return json({ error: "Could not queue the photo. Try again." }, 500);
    return json({ ok: true });
  }
  return json({ error: "Unknown action" }, 400);
});
