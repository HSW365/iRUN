// iRun Ad Maker kit: product scan + AI ad brief. Shared by the irun-admaker function and the self-test.
export const clean = (s: unknown, n: number) => String(s ?? "").replace(/[\u0000-\u001f]/g, " ").replace(/\s+/g, " ").trim().slice(0, n);
export const UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36";
export const STYLES = ["ugc", "bold", "luxe"];
export const VOICES = ["am_michael", "af_heart", "am_fenrir", "af_bella", "bm_george", "af_nicole", "am_puck", "bf_emma"];

// ---------- product scan ----------
export function safeUrl(u: string) {
  try {
    const x = new URL(u.trim().startsWith("http") ? u.trim() : "https://" + u.trim());
    if (!/^https?:$/.test(x.protocol)) return null;
    const h = x.hostname;
    if (!h.includes(".") || /^(localhost|127\.|10\.|192\.168\.|169\.254\.|0\.)/.test(h) || /^172\.(1[6-9]|2\d|3[01])\./.test(h) || h.endsWith(".internal") || h.endsWith(".local")) return null;
    return x;
  } catch { return null; }
}
const decode = (s: string) => s.replace(/&amp;/g, "&").replace(/&quot;/g, '"').replace(/&#0?39;|&apos;/g, "'").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&nbsp;/g, " ").replace(/&#(\d+);/g, (_, n) => String.fromCharCode(Number(n)));
function meta(html: string, key: string) {
  const re = new RegExp(`<meta[^>]+(?:property|name)=["']${key}["'][^>]*>`, "i");
  const tag = html.match(re)?.[0];
  return tag ? decode(tag.match(/content=["']([^"']*)["']/i)?.[1] ?? "") : "";
}
function abs(u: string, base: URL) { try { return new URL(decode(u), base).toString(); } catch { return ""; } }

async function getText(u: string, max = 2_500_000, ua = UA) {
  for (let i = 0; ; i++) {
    const r = await fetch(u, { headers: { "user-agent": ua, accept: "text/html,application/json;q=0.9,*/*;q=0.8", "accept-language": "en-US,en;q=0.9" }, redirect: "follow", signal: AbortSignal.timeout(15000) });
    if ((r.status === 429 || r.status === 503) && i < 3) { // store rate limit: wait and try again
      await r.body?.cancel();
      const wait = Math.min(8, Number(r.headers.get("retry-after")) || 3 * (i + 1));
      await new Promise((ok) => setTimeout(ok, wait * 1000));
      continue;
    }
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const buf = new Uint8Array(await r.arrayBuffer());
    return { text: new TextDecoder().decode(buf.slice(0, max)), url: r.url };
  }
}

export async function scan(raw: string) {
  const u = safeUrl(raw);
  if (!u) throw new Error("That link doesn't look right. Paste the full https:// address.");
  const out: any = { url: u.toString(), images: [] as string[], price: "", currency: "", title: "", description: "", brand: "", colors: [] as string[], logo: "", text: "" };
  const shop = u.pathname.match(/\/products\/([^/?#]+)/);
  if (shop) {
    try {
      const { text } = await getText(`${u.origin}/products/${shop[1]}.js`, 400_000, "iRunAdMaker/1.0 (+https://hsw365.github.io/iRUN/admaker.html)");
      const p = JSON.parse(text);
      out.title = p.title; out.brand = p.vendor; out.type = p.product_type;
      out.description = clean(decode(String(p.description || "").replace(/<[^>]+>/g, " ")), 1800);
      out.price = p.price ? (p.price / 100).toFixed(2) : ""; out.compare_at = p.compare_at_price ? (p.compare_at_price / 100).toFixed(2) : "";
      out.images = (p.images || []).map((s: string) => (s.startsWith("//") ? "https:" + s : s)).slice(0, 10);
      out.shopify = true;
      out.checkout = p.variants?.[0]?.id ? `${u.origin}/cart/${p.variants[0].id}:1` : "";
    } catch { /* fall back to the page */ }
  }
  let html = "";
  try { const r = await getText(u.toString()); html = r.text; out.url = r.url; } catch (e) { if (!out.title) throw new Error(`Couldn't open that page (${(e as Error).message}). Describe the product instead.`); }
  if (html) {
    const base = new URL(out.url);
    out.title ||= clean(meta(html, "og:title") || decode(html.match(/<title[^>]*>([^<]*)/i)?.[1] ?? ""), 140);
    out.description ||= clean(meta(html, "og:description") || meta(html, "description"), 600);
    out.brand ||= clean(meta(html, "og:site_name"), 80);
    const theme = meta(html, "theme-color"); if (/^#[0-9a-f]{3,8}$/i.test(theme)) out.colors.push(theme);
    for (const m of html.matchAll(/<script[^>]+application\/ld\+json[^>]*>([\s\S]*?)<\/script>/gi)) {
      try {
        const d = JSON.parse(m[1]); const items = Array.isArray(d) ? d : d["@graph"] ?? [d];
        for (const it of items) {
          const t = String(it["@type"] ?? "");
          if (/Product/i.test(t)) {
            out.title ||= it.name; out.brand ||= it.brand?.name ?? it.brand ?? "";
            const off = Array.isArray(it.offers) ? it.offers[0] : it.offers;
            if (off?.price && !out.price) { out.price = String(off.price); out.currency = off.priceCurrency ?? ""; }
            const im = Array.isArray(it.image) ? it.image : it.image ? [it.image] : [];
            for (const x of im) out.images.push(abs(typeof x === "string" ? x : x.url, base));
          }
          if (/Organization|SoftwareApplication|LocalBusiness/i.test(t)) {
            out.brand ||= it.name ?? ""; if (it.logo) out.logo ||= abs(typeof it.logo === "string" ? it.logo : it.logo.url, base);
            if (it.offers?.price && !out.price) out.price = String(it.offers.price);
          }
        }
      } catch { /* ignore bad JSON-LD */ }
    }
    const og = meta(html, "og:image"); if (og) out.images.unshift(abs(og, base));
    const icon = html.match(/<link[^>]+rel=["'][^"']*apple-touch-icon[^"']*["'][^>]*>/i)?.[0]?.match(/href=["']([^"']+)/i)?.[1];
    if (icon) out.logo ||= abs(icon, base);
    for (const m of html.matchAll(/<img[^>]+>/gi)) {
      const tag = m[0];
      const src = tag.match(/\s(?:data-src|src)=["']([^"']+)["']/i)?.[1] ?? tag.match(/srcset=["']([^"' ,]+)/i)?.[1];
      if (!src || /\.svg|data:|sprite|icon|logo|pixel|spacer|badge|avatar|1x1/i.test(src)) continue;
      const w = Number(tag.match(/width=["']?(\d+)/i)?.[1] ?? 0); if (w && w < 300) continue;
      out.images.push(abs(src, base));
      if (out.images.length > 24) break;
    }
    const body = html.replace(/<script[\s\S]*?<\/script>|<style[\s\S]*?<\/style>|<noscript[\s\S]*?<\/noscript>|<svg[\s\S]*?<\/svg>/gi, " ");
    const heads = [...body.matchAll(/<h[1-3][^>]*>([\s\S]*?)<\/h[1-3]>/gi)].map((m) => clean(decode(m[1].replace(/<[^>]+>/g, " ")), 120)).filter(Boolean).slice(0, 14);
    out.headings = heads;
    out.text = clean(decode(body.replace(/<[^>]+>/g, " ")), 6000);
    if (!out.price) { const p = out.text.match(/\$\s?(\d{1,4}(?:[.,]\d{2})?)/); if (p) out.price = p[1]; }
  }
  const seen = new Set<string>();
  out.images = out.images.map((s: string) => s.replace(/^http:\/\//, "https://")).filter((s: string) => {
    if (!/^https:\/\//.test(s)) return false;
    const key = (s.split("?")[0].split("/").pop() || s).toLowerCase();
    if (seen.has(key)) return false;
    seen.add(key); return true;
  }).slice(0, 12);
  return out;
}

// ---------- AI brief ----------
const SYSTEM = `You are iRun Ad Maker, the creative director and performance marketer inside iRun by HSW365 Media.
From a scanned product or service page you write a complete ad kit that reads like a top agency wrote it: specific,
benefit-first, human, never generic, never AI-sounding. No fake reviews, ratings, testimonials, customer counts,
awards or claims the page doesn't support. Use the real price only if given. Keep the brand's own name and voice.
Return ONLY one JSON object, no prose, with exactly these keys:
{
 "brand": "brand or business name", "product": "product/service name", "one_liner": "what it is in <=12 words",
 "audience": "who buys it, specific", "pains": ["3 real pains"], "benefits": ["4 concrete benefits, <=7 words each"],
 "offer": "short offer or price line, <=8 words, or empty", "cta": "2-4 word CTA", "accent": "#hex brand-fitting accent color",
 "angles": [{"name": "angle name", "hook": "scroll-stopping hook <=9 words"}] (4 items: problem, desire, proof-of-how-it-works, urgency/offer),
 "statics": [{"layout": "hero|split|problem|stack|offer", "headline": "<=7 words", "sub": "<=14 words", "bullets": ["<=5 words" x3], "badge": "<=3 words", "cta": "<=3 words"}] (5 items, one per layout, in that order),
 "carousel": [{"title": "<=6 words", "body": "<=18 words"}] (5 slides: hook, problem, how it works, what you get, CTA),
 "videos": [
   {"style": "ugc", "title": "<=4 words", "lines": ["5 caption lines, 3-8 words each, first-person POV like a real customer talking"], "say": ["what the narrator says per line, natural spoken English"], "cta": "<=5 words"},
   {"style": "bold", "title": "<=4 words", "lines": ["5 punchy lines, 2-6 words each, ad-agency kinetic type"], "say": ["spoken line per caption"], "cta": "<=5 words"},
   {"style": "luxe", "title": "<=4 words", "lines": ["4 calm premium lines, 3-8 words each"], "say": ["spoken line per caption"], "cta": "<=5 words"}
 ],
 "caption": "Instagram caption, 2-4 short lines, ends with the CTA", "hashtags": ["8 relevant hashtags without #"]
}
Every "say" array has the same length as its "lines". Write brand names how they are said aloud in "say".`;

export function fallbackBrief(p: any, notes: string) {
  const JUNK = /cart|item|menu|log ?in|sign ?in|search|cookie|newsletter|subscribe|more from|you may also|review|shipping|return|account|footer|share|related|recently|quantity|skip to|close|loading/i;
  const shortName = (t: string) => clean(String(t || "").split(/ [—|–-] /).slice(-1)[0].replace(/\([^)]*\)/g, ""), 48) || clean(t, 48);
  const brand = clean(p.brand, 40) || shortName(p.title) || "Your brand";
  const name = shortName(p.title).replace(/^the /i, "") || brand;
  const offer = p.price ? `${p.currency && p.currency !== "USD" ? p.currency + " " : "$"}${p.price}` : "";
  const sentences = String(p.description || notes || "").split(/(?<=[.!?])\s+|\s[•·|]\s/).map((x: string) => clean(x.replace(/[.!?]$/, ""), 80))
    .filter((x: string) => x && x.split(" ").length >= 3 && !JUNK.test(x));
  const ben = [...sentences.filter((x: string) => x.split(" ").length <= 8),
    ...(p.headings ?? []).filter((h: string) => h.split(" ").length <= 7 && h.split(" ").length >= 2 && !JUNK.test(h))]
    .filter((x: string, i: number, a: string[]) => a.indexOf(x) === i).slice(0, 4);
  for (const x of ["Made to last", "Easy to get started", "Built for real results", "Ready when you are"]) if (ben.length < 4) ben.push(x);
  return {
    brand, product: name, one_liner: clean(sentences[0] || p.description || notes, 90), audience: "People who need " + name,
    pains: [], benefits: ben, offer, cta: "Get started",
    accent: p.colors?.[0] || "#22d3ee",
    angles: [{ name: "Story", hook: `Meet ${name}` }, { name: "Desire", hook: ben[0] }, { name: "How it works", hook: "Here's how it works" }, { name: "Offer", hook: offer ? `${name} for ${offer}` : `Try ${name} today` }],
    statics: ["hero", "split", "problem", "stack", "offer"].map((layout, i) => ({ layout, headline: [name, `Why people pick ${brand}`, ben[0], `Meet ${name}`, offer ? offer : "Start today"][i], sub: clean(sentences[0] || p.description || notes, 90), bullets: ben.slice(0, 3), badge: i === 4 ? "Limited" : "New", cta: "Get started" })),
    carousel: [{ title: name, body: clean(sentences.slice(0, 2).join(". ") || p.description || notes, 110) }, { title: "Why it matters", body: clean(sentences[2] || sentences[1] || ben[0], 110) }, { title: "How it works", body: ben.slice(0, 2).join(". ") }, { title: "What you get", body: ben.join(" · ") }, { title: "Get started", body: offer ? `${offer}. Scan or tap the link.` : "Scan or tap the link to start." }],
    videos: [
      { style: "ugc", title: name, lines: [name, ben[0], ben[1], ben[2], offer ? `And it's ${offer}` : "Link's below"], say: [], cta: "Scan to get yours" },
      { style: "bold", title: name, lines: [name, ben[0], ben[1], ben[2], `This is ${brand}`], say: [], cta: "Get yours today" },
      { style: "luxe", title: name, lines: [`Introducing ${name}`, ben[0], ben[1], "Made for people who expect more"], say: [], cta: "Discover more" },
    ],
    caption: `${name}. ${ben.slice(0, 2).join(". ")}.\nTap the link to get yours.`, hashtags: [brand.replace(/[^a-z0-9]/gi, "").toLowerCase(), "shopsmall", "newdrop", "smallbusiness", "hsw365"],
  };
}

function parseKit(text: string) {
  const t = text.replace(/```(?:json)?/gi, "");
  const s = t.indexOf("{"), e = t.lastIndexOf("}");
  if (s < 0 || e <= s) return null;
  const body = t.slice(s, e + 1);
  for (const x of [body, body.replace(/,\s*([}\]])/g, "$1")]) { try { return JSON.parse(x); } catch { /* try the next repair */ } }
  return null;
}

export async function brief(p: any, notes: string, AI_KEY: string, MODEL = "claude-sonnet-5-5") {
  const facts = JSON.stringify({ url: p.url, title: p.title, brand: p.brand, price: p.price, compare_at: p.compare_at, currency: p.currency,
    type: p.type, description: p.description, headings: p.headings, page_text: (p.text || "").slice(0, 4500), owner_notes: notes });
  const errors: string[] = [];
  const until = Date.now() + 110_000; // stay inside the edge function's time limit
  const left = () => Math.max(5000, Math.min(90000, until - Date.now()));
  for (const model of AI_KEY ? [...new Set([MODEL, "claude-sonnet-5-5", "claude-haiku-5-5", "claude-sonnet-4-5"])] : []) {
    const r = await fetch("https://api.anthropic.com/v1/messages", {
      method: "POST", headers: { "x-api-key": AI_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json" },
      body: JSON.stringify({ model, max_tokens: 4000, system: SYSTEM, messages: [{ role: "user", content: "Write the ad kit for this page:\n" + facts }] }),
      signal: AbortSignal.timeout(left()),
    }).catch((e) => { errors.push(`${model}: ${e}`); return null; });
    if (!r) continue;
    const res = await r.json().catch(() => ({}));
    if (!r.ok) {
      errors.push(`${model}: HTTP ${r.status} ${res?.error?.message ?? ""}`.slice(0, 200));
      if (r.status === 401 || r.status === 403) break;
      continue;
    }
    const text = (res.content ?? []).filter((x: any) => x.type === "text").map((x: any) => x.text).join("");
    const kit = parseKit(text);
    if (kit) return { ...kit, ai: true, model };
    errors.push(`${model}: bad JSON`);
  }
  // Free fallback (Pollinations text, OpenAI-compatible): keeps the ad kit AI-written when Claude credits run out.
  const POLL = (globalThis as any).Deno?.env?.get?.("POLLINATIONS_TOKEN") ?? "";
  for (const model of ["openai", "openai", "openai-fast", "openai", "gemini", "deepseek"]) {
    if (Date.now() > until - 8000) { errors.push("out of time"); break; }
    const r = await fetch("https://text.pollinations.ai/openai", {
      method: "POST", headers: { "content-type": "application/json", ...(POLL ? { authorization: `Bearer ${POLL}` } : {}) },
      body: JSON.stringify({ model, messages: [{ role: "system", content: SYSTEM + "\nKeep every string short. Output compact JSON only." }, { role: "user", content: "Write the ad kit for this page:\n" + facts }], response_format: { type: "json_object" }, private: true, seed: Math.floor(Math.random() * 1e6) }),
      signal: AbortSignal.timeout(left()),
    }).catch((e) => { errors.push(`free ${model}: ${e}`); return null; });
    if (!r) continue;
    const res = await r.json().catch(() => ({}));
    if (!r.ok) { errors.push(`free ${model}: HTTP ${r.status}`); if (r.status === 429) await new Promise((ok) => setTimeout(ok, 4000)); continue; }
    const kit = parseKit(String(res?.choices?.[0]?.message?.content ?? ""));
    if (kit && Array.isArray(kit.videos) && Array.isArray(kit.statics)) return { ...kit, ai: true, model: `free:${model}`, ai_note: errors.join(" | ").slice(0, 300) };
    errors.push(`free ${model}: ${kit ? "incomplete kit" : "bad JSON"}`);
  }
  console.error("ad kit AI failed", errors.join(" | "));
  return { ...fallbackBrief(p, notes), ai: false, ai_error: errors.join(" | ").slice(0, 400) };
}

export function tidyBrief(b: any, p: any) {
  b.accent = /^#[0-9a-f]{6}$/i.test(b.accent) ? b.accent : "#22d3ee";
  const n = parseInt(b.accent.slice(1), 16), lum = (0.299 * (n >> 16 & 255) + 0.587 * (n >> 8 & 255) + 0.114 * (n & 255)) / 255;
  if (lum < 0.28) b.accent = "#22d3ee"; // a near-black accent disappears on the dark ad backgrounds
  const r = Math.floor(Math.random() * VOICES.length); // each video gets a different narrator
  b.videos = (Array.isArray(b.videos) ? b.videos : []).filter((v: any) => STYLES.includes(v?.style)).map((v: any, i: number) => {
    const lines = (v.lines ?? []).map((l: string) => clean(l, 60)).filter(Boolean).slice(0, 6);
    const say = (v.say ?? []).map((l: string) => clean(l, 160));
    return { style: v.style, title: clean(v.title, 40), lines, say: lines.map((l: string, k: number) => say[k] || l), cta: clean(v.cta, 40) || "Scan to start",
      voice: VOICES[(r + i * 3) % VOICES.length] };
  });
  b.signup = p.checkout || p.url;
  return b;
}


// One video ad script -> the render spec the runner works from (engine/admaker_video.py).
export function videoSpec(project: any, v: any) {
  const lines = (v.lines ?? []).map((l: string) => clean(l, 60)).filter(Boolean).slice(0, 6);
  const say = lines.map((l: string, i: number) => clean(v.say?.[i], 160) || l);
  const imgs = (Array.isArray(v.images) ? v.images : project.product?.images ?? []).filter((u: string) => safeUrl(u)).slice(0, 8);
  return { style: v.style, title: clean(v.title, 40), lines, say, cta: clean(v.cta, 40) || project.brief?.cta || "Scan to start",
    voice: VOICES.includes(v.voice) ? v.voice : VOICES[0], images: imgs, accent: project.brief?.accent ?? "#22d3ee",
    brand: project.brief?.brand ?? "", product: project.brief?.product ?? "", offer: clean(v.offer ?? project.brief?.offer, 60),
    link: safeUrl(String(v.link ?? "")) ? String(v.link) : project.brief?.signup || project.url || "" };
}
