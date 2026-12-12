// iRun Ad Maker API (admaker.html). Owner only: an Owner PIN session (owner-login.js) or the owner key.
// Link in -> product scan -> AI ad brief (angles, static ads, carousel, video scripts, captions) -> creatives.
// Static ads and carousels are drawn in the browser and saved here; video ads are queued for the GitHub runner
// (engine/admaker_jobs.py), which renders them, posts the ones the owner sends, and refreshes their stats.
// Meta campaigns are created PAUSED through the Marketing API once META_ADS_TOKEN, META_AD_ACCOUNT_ID and
// META_PAGE_ID are set as function secrets; nothing spends until the owner switches the campaign on.
import { createClient } from "jsr:@supabase/supabase-js@2";
import { brief, clean, safeUrl, scan, STYLES, tidyBrief, UA, videoSpec } from "./kit.ts";

const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
const AI_KEY = Deno.env.get("ANTHROPIC_API_KEY") ?? "";
const MODEL = Deno.env.get("IRUN_MODEL") ?? "claude-sonnet-5-5";
const META = { token: Deno.env.get("META_ADS_TOKEN") ?? "", account: Deno.env.get("META_AD_ACCOUNT_ID") ?? "",
  page: Deno.env.get("META_PAGE_ID") ?? "", ig: Deno.env.get("META_IG_ACTOR_ID") ?? "" };
const GRAPH = "https://graph.facebook.com/v21.0";
const BUCKET = "irun-ads";
const cors = { "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "content-type, authorization, apikey, x-client-info", "Access-Control-Allow-Methods": "GET, POST, OPTIONS" };
const json = (b: unknown, s = 200) => new Response(JSON.stringify(b), { status: s, headers: { ...cors, "Content-Type": "application/json" } });
const now = () => new Date().toISOString();
// Wake the GitHub runner right away (otherwise its 10-minute schedule picks the work up).
async function dispatch() {
  const tok = Deno.env.get("GH_DISPATCH_TOKEN");
  if (tok) await fetch("https://api.github.com/repos/HSW365/iRUN/dispatches", { method: "POST", headers: { authorization: `Bearer ${tok}`, accept: "application/vnd.github+json", "user-agent": "irun-admaker" }, body: JSON.stringify({ event_type: "irun-admaker" }) }).catch(() => null);
}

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
async function isOwner(token: string, owner: string) {
  if (token && (await pinSession(token))) return true;
  if (!owner) return false;
  const { data } = await db.from("irun_settings").select("value").eq("key", "owner_key").maybeSingle();
  return !!data?.value && owner === data.value;
}

// ---------- Meta Marketing API ----------
async function graph(path: string, params: Record<string, unknown>, method = "POST") {
  const body = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") body.set(k, typeof v === "string" ? v : JSON.stringify(v));
  body.set("access_token", META.token);
  const url = method === "GET" ? `${GRAPH}/${path}?${body}` : `${GRAPH}/${path}`;
  const r = await fetch(url, method === "GET" ? {} : { method, body });
  const j = await r.json().catch(() => ({}));
  if (!r.ok || j.error) throw new Error(j.error?.error_user_msg || j.error?.message || `Meta returned HTTP ${r.status}`);
  return j;
}
const OBJECTIVES: Record<string, { objective: string; goal: string }> = {
  traffic: { objective: "OUTCOME_TRAFFIC", goal: "LINK_CLICKS" },
  awareness: { objective: "OUTCOME_AWARENESS", goal: "REACH" },
  engagement: { objective: "OUTCOME_ENGAGEMENT", goal: "POST_ENGAGEMENT" },
};

async function launch(project: any, plan: any, creatives: any[]) {
  const act = META.account.startsWith("act_") ? META.account : `act_${META.account}`;
  const obj = OBJECTIVES[plan.objective] ?? OBJECTIVES.traffic;
  const link = project.brief?.signup || project.url;
  const camp = await graph(`${act}/campaigns`, { name: `iRun · ${project.brief?.product ?? "Ad"} · ${new Date().toISOString().slice(0, 10)}`, objective: obj.objective, status: "PAUSED", special_ad_categories: [] });
  const targeting: any = { age_min: plan.age_min, age_max: plan.age_max, geo_locations: { countries: plan.countries?.length ? plan.countries : ["US"] }, publisher_platforms: ["facebook", "instagram"] };
  if (plan.gender === "men") targeting.genders = [1]; else if (plan.gender === "women") targeting.genders = [2];
  if (plan.zips?.length) targeting.geo_locations = { zips: plan.zips.map((z: string) => ({ key: `US:${z}` })) };
  const start = new Date(Date.now() + 10 * 60000);
  const set = await graph(`${act}/adsets`, {
    name: `${plan.objective} · ${targeting.age_min}-${targeting.age_max}`, campaign_id: camp.id, status: "PAUSED",
    billing_event: "IMPRESSIONS", optimization_goal: obj.goal, bid_strategy: "LOWEST_COST_WITHOUT_CAP", targeting,
    start_time: start.toISOString(),
    ...(plan.budget_type === "lifetime"
      ? { lifetime_budget: Math.round(plan.budget * 100), end_time: new Date(start.getTime() + plan.days * 864e5).toISOString() }
      : { daily_budget: Math.round(plan.budget * 100) }),
  });
  const ads: any[] = [];
  for (const c of creatives) {
    const message = [project.brief?.caption, (project.brief?.hashtags ?? []).map((h: string) => "#" + h).join(" ")].filter(Boolean).join("\n\n");
    const cta = { type: plan.objective === "traffic" ? "SIGN_UP" : "LEARN_MORE", value: { link } };
    let spec: any;
    if (c.kind === "video") {
      const v = await graph(`${act}/advideos`, { file_url: c.media_url, name: c.spec?.title ?? "iRun ad" });
      spec = { page_id: META.page, ...(META.ig ? { instagram_user_id: META.ig } : {}),
        video_data: { video_id: v.id, image_url: c.poster_url, message, title: project.brief?.product, call_to_action: cta } };
    } else {
      const url = c.kind === "carousel" ? (c.media ?? [])[0] : c.media_url;
      const bytes = new Uint8Array(await (await fetch(url)).arrayBuffer());
      let bin = ""; for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
      const img = await graph(`${act}/adimages`, { bytes: btoa(bin) });
      const hash = (Object.values(img.images ?? {})[0] as any)?.hash;
      spec = { page_id: META.page, ...(META.ig ? { instagram_user_id: META.ig } : {}),
        link_data: { image_hash: hash, link, message, name: project.brief?.product, call_to_action: cta } };
    }
    const cr = await graph(`${act}/adcreatives`, { name: `iRun ${c.kind} ${c.id.slice(0, 8)}`, object_story_spec: spec });
    const ad = await graph(`${act}/ads`, { name: `iRun ${c.style ?? c.kind} ${c.format}`, adset_id: set.id, creative: { creative_id: cr.id }, status: "PAUSED" });
    await db.from("irun_ad_creatives").update({ meta: { ad_id: ad.id, creative_id: cr.id }, updated_at: now() }).eq("id", c.id);
    ads.push({ creative: c.id, ad_id: ad.id });
  }
  return { campaign_id: camp.id, adset_id: set.id, ads, status: "PAUSED", created_at: now() };
}

// ---------- handler ----------
Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors });
  const qs = new URL(req.url).searchParams;

  // Image proxy so the browser can draw product photos onto ad canvases (owner session required).
  if (req.method === "GET" && qs.get("img")) {
    if (!(await isOwner(qs.get("t") ?? "", ""))) return new Response("unauthorized", { status: 401, headers: cors });
    const u = safeUrl(qs.get("img")!);
    if (!u) return new Response("bad url", { status: 400, headers: cors });
    const r = await fetch(u, { headers: { "user-agent": UA, accept: "image/*" }, redirect: "follow", signal: AbortSignal.timeout(15000) }).catch(() => null);
    const type = r?.headers.get("content-type") ?? "";
    if (!r?.ok || !/^image\/(jpeg|png|webp|gif|avif)/.test(type)) return new Response("not an image", { status: 415, headers: cors });
    const buf = await r.arrayBuffer();
    if (buf.byteLength > 12 * 1048576) return new Response("too big", { status: 413, headers: cors });
    return new Response(buf, { headers: { ...cors, "Content-Type": type, "Cache-Control": "private, max-age=3600" } });
  }
  if (req.method !== "POST") return json({ error: "Method not allowed" }, 405);
  const b = await req.json().catch(() => ({}));
  if (!(await isOwner(String(b.token ?? ""), String(b.owner ?? "")))) return json({ error: "Sign in with your owner PIN first." }, 401);

  try {
    if (b.a === "status") return json({ ai: true, meta: !!(META.token && META.account && META.page) });

    if (b.a === "list") {
      const { data: projects } = await db.from("irun_ad_projects").select("id,url,product,brief,status,created_at").order("created_at", { ascending: false }).limit(40);
      return json({ projects: (projects ?? []).map((p) => ({ id: p.id, url: p.url, created_at: p.created_at, name: p.brief?.product || p.product?.title || p.url, image: p.product?.images?.[0] ?? "" })) });
    }

    if (b.a === "scan") {
      const notes = clean(b.notes, 1500);
      const urlIn = clean(b.url, 600);
      if (!urlIn && notes.length < 12) return json({ error: "Paste a link, or describe what you sell in a sentence or two." }, 400);
      const product = urlIn ? await scan(urlIn) : { url: "", images: [], title: "", description: notes, text: notes, colors: [] };
      for (const im of (Array.isArray(b.images) ? b.images : []).slice(0, 8)) if (/^https:\/\/[a-z0-9]+\.supabase\.co\/storage\/v1\/object\/public\/irun-ads\//.test(im)) product.images.unshift(im);
      if (b.signup && safeUrl(String(b.signup))) product.checkout = String(b.signup);
      const kit = tidyBrief(await brief(product, notes, AI_KEY, MODEL), product);
      delete product.text;
      const { data, error } = await db.from("irun_ad_projects").insert({ url: product.url || null, notes, product, brief: kit }).select("*").single();
      if (error) throw new Error(error.message);
      if (!product.images.length && product.url) await dispatch(); // runner takes phone screenshots of the page
      return json({ project: data, creatives: [] });
    }

    if (b.a === "upload") {
      const ext = ({ "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "video/mp4": "mp4" } as Record<string, string>)[String(b.type)];
      if (!ext) return json({ error: "Use a JPG, PNG, WEBP or MP4 file." }, 400);
      if (!(Number(b.size) > 0 && Number(b.size) <= 60 * 1048576)) return json({ error: "That file is too big (60 MB max)." }, 400);
      const path = `admaker/${b.kind === "creative" ? "creatives" : "uploads"}/${crypto.randomUUID()}.${ext}`;
      const { data, error } = await db.storage.from(BUCKET).createSignedUploadUrl(path);
      if (error || !data) return json({ error: "Upload failed. Try again." }, 500);
      return json({ path, url: data.signedUrl, public: db.storage.from(BUCKET).getPublicUrl(path).data.publicUrl });
    }

    const pid = String(b.project_id ?? "");
    if (["view", "save", "render", "campaign", "launch", "activate", "meta_stats", "delete_project", "update_brief"].includes(b.a)) {
      if (!/^[0-9a-f-]{36}$/.test(pid)) return json({ error: "Unknown project." }, 400);
      const { data: project } = await db.from("irun_ad_projects").select("*").eq("id", pid).maybeSingle();
      if (!project) return json({ error: "Unknown project." }, 404);
      const creatives = async () => (await db.from("irun_ad_creatives").select("*").eq("project_id", pid).order("created_at")).data ?? [];

      if (b.a === "view") return json({ project, creatives: await creatives() });

      if (b.a === "update_brief") {
        const kit = { ...project.brief, ...(typeof b.brief === "object" ? b.brief : {}) };
        await db.from("irun_ad_projects").update({ brief: kit, updated_at: now() }).eq("id", pid);
        return json({ ok: true });
      }

      if (b.a === "save") { // a static ad or carousel the browser drew and uploaded
        const kind = b.kind === "carousel" ? "carousel" : "image";
        const urls = (Array.isArray(b.media) ? b.media : [b.media_url]).filter((u: string) => typeof u === "string" && u.includes(`/object/public/${BUCKET}/admaker/creatives/`)).slice(0, 10);
        if (!urls.length) return json({ error: "Upload the image first." }, 400);
        const { data } = await db.from("irun_ad_creatives").insert({ project_id: pid, kind, format: clean(b.format, 8) || "1:1", style: clean(b.style, 20),
          spec: typeof b.spec === "object" ? b.spec : {}, media_url: urls[0], poster_url: urls[0], media: urls, status: "ready", progress: "Ready" }).select("*").single();
        return json({ creative: data });
      }

      if (b.a === "render") { // queue a video ad for the runner
        const v = b.video ?? {};
        if (!STYLES.includes(v.style)) return json({ error: "Pick a video style." }, 400);
        const spec = videoSpec(project, v);
        if (spec.lines.length < 3) return json({ error: "A video needs at least 3 lines." }, 400);
        const { data: active } = await db.from("irun_ad_creatives").select("id").eq("kind", "video").in("status", ["queued", "rendering"]);
        if ((active ?? []).length >= 6) return json({ error: "6 videos are already rendering. Start more when one finishes." }, 409);
        const { data } = await db.from("irun_ad_creatives").insert({ project_id: pid, kind: "video", format: "9:16", style: v.style, spec, status: "queued", progress: "Waiting for the renderer" }).select("*").single();
        await dispatch();
        return json({ creative: data });
      }

      if (b.a === "campaign") {
        const p = b.plan ?? {};
        const plan = { objective: OBJECTIVES[p.objective] ? p.objective : "traffic", budget_type: p.budget_type === "lifetime" ? "lifetime" : "daily",
          budget: Math.max(1, Math.min(10000, Number(p.budget) || 10)), days: Math.max(1, Math.min(90, Math.floor(Number(p.days) || 7))),
          age_min: Math.max(18, Math.min(65, Math.floor(Number(p.age_min) || 21))), age_max: Math.max(18, Math.min(65, Math.floor(Number(p.age_max) || 55))),
          gender: ["men", "women"].includes(p.gender) ? p.gender : "all",
          countries: (Array.isArray(p.countries) ? p.countries : ["US"]).map((c: string) => clean(c, 2).toUpperCase()).filter((c: string) => /^[A-Z]{2}$/.test(c)).slice(0, 10),
          zips: (Array.isArray(p.zips) ? p.zips : []).map((z: string) => clean(z, 5)).filter((z: string) => /^\d{5}$/.test(z)).slice(0, 50),
          creatives: (Array.isArray(p.creatives) ? p.creatives : []).filter((x: string) => /^[0-9a-f-]{36}$/.test(x)).slice(0, 10) };
        if (plan.age_max < plan.age_min) plan.age_max = plan.age_min;
        const campaign = { ...project.campaign, plan, saved_at: now() };
        await db.from("irun_ad_projects").update({ campaign, updated_at: now() }).eq("id", pid);
        return json({ campaign, meta: !!(META.token && META.account && META.page) });
      }

      if (b.a === "launch") {
        if (!(META.token && META.account && META.page)) return json({ error: "Connect your Meta ad account first.", need: "meta" }, 412);
        const plan = project.campaign?.plan;
        if (!plan?.creatives?.length) return json({ error: "Save the campaign with at least one ad first." }, 400);
        if (project.campaign?.meta?.campaign_id) return json({ error: "This campaign is already on Meta." }, 409);
        const { data: cs } = await db.from("irun_ad_creatives").select("*").in("id", plan.creatives).eq("status", "ready");
        if (!cs?.length) return json({ error: "Those ads aren't ready yet." }, 409);
        const m = await launch(project, plan, cs);
        const campaign = { ...project.campaign, meta: m };
        await db.from("irun_ad_projects").update({ campaign, updated_at: now() }).eq("id", pid);
        return json({ campaign });
      }

      if (b.a === "activate") { // owner switches a paused Meta campaign on or off (this is what starts spend)
        const m = project.campaign?.meta;
        if (!m?.campaign_id) return json({ error: "Launch the campaign first." }, 400);
        if (b.confirm !== "START" && b.on) return json({ error: "Type START to switch spending on." }, 400);
        const status = b.on ? "ACTIVE" : "PAUSED";
        for (const id of [m.campaign_id, m.adset_id, ...(m.ads ?? []).map((x: any) => x.ad_id)]) await graph(id, { status });
        const campaign = { ...project.campaign, meta: { ...m, status, switched_at: now() } };
        await db.from("irun_ad_projects").update({ campaign, updated_at: now() }).eq("id", pid);
        return json({ campaign });
      }

      if (b.a === "meta_stats") {
        const m = project.campaign?.meta;
        if (!m?.campaign_id || !META.token) return json({ rows: [] });
        const r = await graph(`${m.campaign_id}/insights`, { level: "ad", fields: "ad_id,ad_name,spend,impressions,reach,clicks,ctr,cpc,cpm", date_preset: "maximum" }, "GET");
        return json({ rows: r.data ?? [] });
      }

      if (b.a === "delete_project") {
        const cs = await creatives();
        const paths = cs.flatMap((c: any) => [c.media_url, c.poster_url, ...(c.media ?? [])]).filter(Boolean)
          .map((u: string) => u.split(`/object/public/${BUCKET}/`)[1]).filter(Boolean);
        if (paths.length) await db.storage.from(BUCKET).remove([...new Set(paths)] as string[]);
        await db.from("irun_ad_projects").delete().eq("id", pid);
        return json({ ok: true });
      }
    }

    const cid = String(b.id ?? "");
    if (["post", "unpost", "delete", "retry"].includes(b.a)) {
      if (!/^[0-9a-f-]{36}$/.test(cid)) return json({ error: "Unknown ad." }, 400);
      const { data: c } = await db.from("irun_ad_creatives").select("*").eq("id", cid).maybeSingle();
      if (!c) return json({ error: "Unknown ad." }, 404);
      if (b.a === "post") { // the owner sends this ad to Instagram; the runner publishes it on its next pass
        if (c.status !== "ready") return json({ error: "That ad isn't ready yet." }, 409);
        if (["requested", "posted"].includes(c.post_status)) return json({ ok: true });
        await db.from("irun_ad_creatives").update({ post_status: "requested", post: { caption: clean(b.caption, 2200), story: !!b.story, requested_at: now() }, updated_at: now() }).eq("id", cid);
        return json({ ok: true });
      }
      if (b.a === "unpost") {
        if (c.post_status === "requested") await db.from("irun_ad_creatives").update({ post_status: "none", post: {}, updated_at: now() }).eq("id", cid);
        return json({ ok: true });
      }
      if (b.a === "retry") {
        if (c.status === "failed") await db.from("irun_ad_creatives").update({ status: "queued", error: null, progress: "Waiting for the renderer", updated_at: now() }).eq("id", cid);
        if (c.post_status === "failed") await db.from("irun_ad_creatives").update({ post_status: "requested", updated_at: now() }).eq("id", cid);
        return json({ ok: true });
      }
      if (b.a === "delete") {
        if (c.status === "rendering") return json({ error: "Wait for it to finish rendering." }, 409);
        const paths = [c.media_url, c.poster_url, ...(c.media ?? [])].filter(Boolean).map((u: string) => u.split(`/object/public/${BUCKET}/`)[1]).filter(Boolean);
        if (paths.length) await db.storage.from(BUCKET).remove([...new Set(paths)] as string[]);
        await db.from("irun_ad_creatives").delete().eq("id", cid);
        return json({ ok: true });
      }
    }
    return json({ error: "Unknown action" }, 400);
  } catch (e) {
    console.error("admaker", e);
    return json({ error: e instanceof Error ? e.message : "Something went wrong. Try again." }, 500);
  }
});
