// iRun Ad Maker self-test: runs the same scan + AI brief as the irun-admaker function on one link, saves the
// project, and queues its video ads for the runner. Used from the Actions tab (admaker-jobs.yml, input "selftest").
//   deno run --allow-net --allow-env engine/admaker_selftest.ts https://example.com/products/thing [styles]
import { brief, scan, tidyBrief, videoSpec } from "../supabase/functions/irun-admaker/kit.ts";

const URL_ = Deno.env.get("SUPABASE_URL")!;
const KEY = Deno.env.get("SUPABASE_SERVICE_KEY")!;
const h = { apikey: KEY, authorization: `Bearer ${KEY}`, "content-type": "application/json", prefer: "return=representation" };
const link = Deno.args[0];
const styles = (Deno.args[1] || "ugc,bold,luxe").split(",");
if (!link) throw new Error("Pass a link");

const product: any = await scan(link);
if (Deno.args[2]) product.checkout = Deno.args[2];
const kit: any = tidyBrief(await brief(product, "", Deno.env.get("ANTHROPIC_API_KEY") ?? "", Deno.env.get("IRUN_MODEL") ?? "claude-sonnet-5-5"), product);
delete product.text;
const r = await fetch(`${URL_}/rest/v1/irun_ad_projects`, { method: "POST", headers: h, body: JSON.stringify({ url: product.url, notes: "self-test", product, brief: kit }) });
if (!r.ok) throw new Error(`project insert: ${r.status} ${await r.text()}`);
const project = (await r.json())[0];
console.log(JSON.stringify({ project: project.id, title: product.title, brand: kit.brand, price: product.price, images: product.images.length, ai: kit.ai,
  hooks: (kit.angles ?? []).map((a: any) => a.hook), ai_error: kit.ai_error, model: kit.model, statics: (kit.statics ?? []).length, carousel: (kit.carousel ?? []).length }, null, 1));
for (const v of kit.videos.filter((x: any) => styles.includes(x.style))) {
  const spec = videoSpec(project, v);
  const q = await fetch(`${URL_}/rest/v1/irun_ad_creatives`, { method: "POST", headers: h,
    body: JSON.stringify({ project_id: project.id, kind: "video", format: "9:16", style: v.style, spec, status: "queued", progress: "Waiting for the renderer" }) });
  if (!q.ok) throw new Error(`creative insert: ${q.status} ${await q.text()}`);
  console.log(`queued ${v.style} video: ${spec.lines.join(" / ")} | voice ${spec.voice}`);
}
