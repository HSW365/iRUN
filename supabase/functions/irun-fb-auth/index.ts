// iRun Facebook Page connect + autopilot switch (facebook.html). The owner connects a Facebook Page once, from a phone.
//
//   GET  ?a=config                                  -> {ready, redirect_uri, scopes}  (Meta app keys saved?)
//   POST {a:"save_keys", t, app_id, app_secret}     owner only: saves the Meta app ID + secret server side
//   POST {a:"login", t, account}                    owner only -> {url} of Facebook's login dialog (state "fb.<signed>")
//   POST {a:"exchange", code, state}                -> long-lived Page tokens kept server side; auto-picks the Page when obvious
//   POST {a:"status", t}                            owner only: connected Page, Pages to pick from, autopilot on/off
//   POST {a:"set_page", t, account, page_id}        owner only: the Page iRun posts to for that account
//   POST {a:"set_live", t, account, live}           owner only: turns the daily Page autopilot on or off
//   POST {a:"inbox", t, account}                    owner only: newest Page messages + comments on the Page's posts
//   POST {a:"reply", t, account, kind, to, text}    owner only, on the owner's press: answers a message or comment
//   POST {a:"make_demo", t, business, trade, phone, area}  owner only: a private QUEENEE demo site -> {link}
//                                                   Replies only go to people who wrote to the Page first.
//
// Owner token = the HSW365 owner PIN session (owner-pin function, localStorage "hsw_owner").
// Page token lands in irun_tokens as "facebook:<account>" (value = Page token, refresh_value = Page id). Page tokens made
// from a long-lived user token don't expire. Keys: irun_settings facebook_app_id / facebook_app_secret, or the
// FB_APP_ID / FB_APP_SECRET function secrets. Organic posting only: no ads permissions are ever asked for.
import { createClient } from "npm:@supabase/supabase-js@2";

const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
const SITE = "https://hsw365.github.io/iRUN/";
const REDIRECT = SITE + "callback.html"; // must be in the Meta app's Valid OAuth Redirect URIs
const SCOPES = "pages_show_list,pages_read_engagement,pages_manage_posts,business_management,pages_messaging,pages_read_user_content,pages_manage_engagement";
const V = "v23.0";
const GRAPH = `https://graph.facebook.com/${V}`;

const cors = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
};
const json = (b: unknown, s = 200) => new Response(JSON.stringify(b), { status: s, headers: { ...cors, "Content-Type": "application/json" } });

const enc = new TextEncoder();
const b64u = (bytes: Uint8Array) => btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const fromB64u = (s: string) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((s.length + 3) % 4)), (c) => c.charCodeAt(0));
async function hmac(secret: string, data: string) {
  const k = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return new Uint8Array(await crypto.subtle.sign("HMAC", k, enc.encode(data)));
}
const same = (a: Uint8Array, b: Uint8Array) => a.length === b.length && a.every((x, i) => x === b[i]);

async function setting(key: string) {
  const { data } = await db.from("irun_settings").select("value").eq("key", key).maybeSingle();
  return data?.value ?? null;
}
async function putSetting(key: string, value: unknown) {
  const { error } = await db.from("irun_settings").upsert({ key, value: typeof value === "string" ? value : JSON.stringify(value) });
  if (error) throw new Error(error.message);
}
const parse = (v: unknown) => { try { return v ? JSON.parse(String(v)) : null; } catch { return null; } };
async function keys() {
  const id = Deno.env.get("FB_APP_ID") || (await setting("facebook_app_id")) || "";
  const secret = Deno.env.get("FB_APP_SECRET") || (await setting("facebook_app_secret")) || "";
  return { id: String(id), secret: String(secret) };
}

async function isOwner(t: unknown) {
  const [exp, sig] = String(t ?? "").split(".");
  if (!exp || !sig || Number(exp) < Date.now()) return false;
  const { data } = await db.from("owner_pin").select("token_secret").eq("id", 1).maybeSingle();
  if (!data?.token_secret) return false;
  try { return same(fromB64u(sig), await hmac(data.token_secret, exp)); } catch { return false; }
}

async function signState(o: Record<string, unknown>, secret: string) {
  const body = b64u(enc.encode(JSON.stringify(o)));
  return `fb.${body}.${b64u(await hmac(secret, body))}`;
}
async function readState(s: string, secret: string) {
  const [p, body, sig] = String(s ?? "").split(".");
  if (p !== "fb" || !body || !sig) return null;
  try {
    if (!same(fromB64u(sig), await hmac(secret, body))) return null;
    const o = JSON.parse(new TextDecoder().decode(fromB64u(body)));
    return o.exp > Date.now() ? o : null;
  } catch { return null; }
}
const cleanAccount = (a: unknown) => String(a || "hsw365media").toLowerCase().replace(/^@/, "").replace(/[^a-z0-9_.-]/g, "").slice(0, 40) || "hsw365media";

async function graph(path: string, params: Record<string, string>) {
  const u = new URL(GRAPH + path);
  for (const [k, v] of Object.entries(params)) u.searchParams.set(k, v);
  const r = await fetch(u);
  const body = await r.json().catch(() => ({}));
  if (!r.ok || body.error) throw new Error(body.error?.message || `Facebook said ${r.status}`);
  return body;
}

// Pick the Page: one Page, or the one whose name matches the account (hsw365media -> "Hsw365media").
function obvious(pages: any[], account: string) {
  if (pages.length === 1) return pages[0];
  const n = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, "");
  return pages.find((p) => n(p.name) === n(account)) || null;
}

async function usePage(account: string, page: any) {
  const { error } = await db.from("irun_tokens").upsert({
    name: `facebook:${account}`, value: page.access_token, refresh_value: page.id, expires_at: null, updated_at: new Date().toISOString(),
  });
  if (error) throw new Error(error.message);
  await putSetting(`facebook_page:${account}`, { id: page.id, name: page.name, category: page.category ?? "", picture: page.picture ?? "" });
}

async function login(b: any) {
  const { id, secret } = await keys();
  if (!id || !secret) return json({ error: "Save your Meta app keys first (step 2)." }, 503);
  if (!(await isOwner(b.t))) return json({ error: "Sign in with your owner PIN first." }, 401);
  const st = { acct: cleanAccount(b.account), n: crypto.randomUUID(), exp: Date.now() + 15 * 60_000 };
  const a = new URL(`https://www.facebook.com/${V}/dialog/oauth`);
  a.searchParams.set("client_id", id);
  a.searchParams.set("redirect_uri", REDIRECT);
  a.searchParams.set("response_type", "code");
  a.searchParams.set("scope", SCOPES);
  a.searchParams.set("state", await signState(st, secret));
  return json({ url: a.toString() });
}

async function exchange(b: any) {
  const { id, secret } = await keys();
  if (!id || !secret) return json({ error: "Facebook isn't set up in iRun yet." }, 503);
  const st = await readState(b.state, secret);
  if (!st) return json({ error: "This Facebook login link expired. Start again." }, 400);
  const code = String(b.code ?? "");
  if (!code) return json({ error: "Facebook didn't send a login code." }, 400);
  const short = await graph("/oauth/access_token", { client_id: id, client_secret: secret, redirect_uri: REDIRECT, code });
  const long = await graph("/oauth/access_token", { grant_type: "fb_exchange_token", client_id: id, client_secret: secret, fb_exchange_token: short.access_token });
  const res = await graph("/me/accounts", { fields: "id,name,category,access_token,tasks,picture{url}", limit: "100", access_token: long.access_token });
  const pages = (res.data ?? []).filter((p: any) => p.access_token).map((p: any) => ({
    id: String(p.id), name: String(p.name ?? ""), category: p.category ?? "", access_token: p.access_token,
    can_post: !p.tasks || p.tasks.includes("CREATE_CONTENT"), picture: p.picture?.data?.url ?? "",
  }));
  if (!pages.length) return json({ error: "Facebook didn't share any Pages. Log in again and tick your Page when Facebook asks which Pages iRun can use." }, 400);
  // Tokens for the Pages he shared stay server side until he picks one.
  await putSetting(`facebook_pages_pending:${st.acct}`, pages);
  const pick = obvious(pages, st.acct);
  if (pick) await usePage(st.acct, pick);
  return json({ ok: true, account: st.acct, page: pick ? pick.name : "", pages: pages.length });
}

async function saveKeys(b: any) {
  if (!(await isOwner(b.t))) return json({ error: "Sign in with your owner PIN first." }, 401);
  // Forgiving paste: digits only for the ID, no spaces in the secret. Facebook itself then checks the pair.
  const id = String(b.app_id ?? "").replace(/\D/g, "");
  const secret = String(b.app_secret ?? "").replace(/\s/g, "");
  if (id.length < 8 || secret.length < 16) return json({ error: "Paste the App ID (a long number) and the App secret from App settings > Basic. Tap Show next to App secret to copy it." }, 400);
  const r = await fetch(`${GRAPH}/${id}?fields=name&access_token=${encodeURIComponent(id + "|" + secret)}`);
  const app = await r.json().catch(() => ({}));
  if (!r.ok || app.error) {
    const msg = String(app.error?.message || `Facebook said ${r.status}`);
    const hint = /secret/i.test(msg) ? " The App secret doesn't match this App ID."
      : /does not exist|Unsupported get request|cannot be loaded/i.test(msg) ? " That App ID wasn't found. Use the App ID at the top of App settings > Basic, not the Instagram app ID."
      : "";
    return json({ error: "Facebook didn't accept those keys." + hint + " (" + msg.slice(0, 160) + ")" }, 400);
  }
  await putSetting("facebook_app_id", id);
  await putSetting("facebook_app_secret", secret);
  return json({ ok: true, app: app.name ?? "" });
}

async function status(b: any) {
  if (!(await isOwner(b.t))) return json({ error: "Sign in with your owner PIN first." }, 401);
  const account = cleanAccount(b.account);
  const { id, secret } = await keys();
  const page = parse(await setting(`facebook_page:${account}`));
  const pending = (parse(await setting(`facebook_pages_pending:${account}`)) ?? []).map((p: any) => ({ id: p.id, name: p.name, category: p.category, can_post: p.can_post }));
  const live = String(await setting(`fbpage_live:${account}`) ?? "") === "true";
  const { data: tok } = await db.from("irun_tokens").select("updated_at").eq("name", `facebook:${account}`).maybeSingle();
  return json({ ready: !!(id && secret), account, page: tok ? page : null, connected_at: tok?.updated_at ?? null, pages: pending, live });
}

async function setPage(b: any) {
  if (!(await isOwner(b.t))) return json({ error: "Sign in with your owner PIN first." }, 401);
  const account = cleanAccount(b.account);
  const pages = parse(await setting(`facebook_pages_pending:${account}`)) ?? [];
  const p = pages.find((x: any) => x.id === String(b.page_id ?? ""));
  if (!p) return json({ error: "Pick one of your Pages. If yours isn't listed, connect again and tick it." }, 400);
  await usePage(account, p);
  return json({ ok: true, page: { id: p.id, name: p.name } });
}

async function setLive(b: any) {
  if (!(await isOwner(b.t))) return json({ error: "Sign in with your owner PIN first." }, 401);
  const account = cleanAccount(b.account);
  const on = b.live === true;
  if (on) {
    const { data } = await db.from("irun_tokens").select("name").eq("name", `facebook:${account}`).maybeSingle();
    if (!data) return json({ error: "Connect your Facebook Page first." }, 400);
  }
  await putSetting(`fbpage_live:${account}`, on ? "true" : "false");
  await putSetting(`fbpage_live_at:${account}`, new Date().toISOString());
  return json({ ok: true, live: on });
}

async function pageToken(account: string) {
  const { data } = await db.from("irun_tokens").select("value,refresh_value").eq("name", `facebook:${account}`).maybeSingle();
  if (!data?.value) throw new Error("Connect your Facebook Page first.");
  return { tok: String(data.value), pid: String(data.refresh_value) };
}
async function fb(path: string, tok: string, init?: RequestInit) {
  const r = await fetch(`${GRAPH}/${path}${path.includes("?") ? "&" : "?"}access_token=${encodeURIComponent(tok)}`, init);
  const j = await r.json().catch(() => ({}));
  if (!r.ok || j.error) throw new Error("Facebook: " + (j.error?.message || r.status));
  return j;
}

async function inbox(b: any) {
  if (!(await isOwner(b.t))) return json({ error: "Sign in with your owner PIN first." }, 401);
  const { tok, pid } = await pageToken(cleanAccount(b.account));
  const items: any[] = [];
  const conv = await fb(`${pid}/conversations?platform=messenger&limit=25&fields=updated_time,participants,messages.limit(1){message,from,created_time}`, tok).catch((e) => ({ error: String(e.message) }));
  for (const c of conv.data ?? []) {
    const m = c.messages?.data?.[0];
    const who = (c.participants?.data ?? []).find((p: any) => p.id !== pid);
    if (!m || !who || m.from?.id === pid) continue; // already answered
    const age = Date.now() - Date.parse(m.created_time);
    items.push({ kind: "message", to: who.id, name: who.name, text: m.message ?? "", at: m.created_time, open: age < 24 * 3600e3 });
  }
  const posts = await fb(`${pid}/posts?limit=15&fields=id,message,created_time,comments.limit(50).filter(stream){id,from,message,created_time,comment_count}`, tok).catch((e) => ({ error: String(e.message) }));
  for (const p of posts.data ?? []) for (const c of p.comments?.data ?? []) {
    if (!c.from || c.from.id === pid || c.comment_count > 0) continue;
    items.push({ kind: "comment", to: c.id, name: c.from.name, text: c.message ?? "", at: c.created_time, post: String(p.message ?? "").slice(0, 80), open: true });
  }
  items.sort((a, b2) => Date.parse(b2.at) - Date.parse(a.at));
  return json({ items, errors: [conv.error, posts.error].filter(Boolean) });
}

async function reply(b: any) {
  if (!(await isOwner(b.t))) return json({ error: "Sign in with your owner PIN first." }, 401);
  const { tok, pid } = await pageToken(cleanAccount(b.account));
  const text = String(b.text ?? "").trim().slice(0, 1900), to = String(b.to ?? "");
  if (!text || !/^[\d_]+$/.test(to)) return json({ error: "Write a reply first." }, 400);
  const post = (path: string, body: unknown) => fb(path, tok, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (b.kind === "message") await post(`${pid}/messages`, { recipient: { id: to }, messaging_type: "RESPONSE", message: { text } });
  else if (b.kind === "private") await post(`${pid}/messages`, { recipient: { comment_id: to }, message: { text } });
  else if (b.kind === "comment") await post(`${to}/comments`, { message: text });
  else return json({ error: "Unknown reply type." }, 400);
  return json({ ok: true });
}

const LOOKS: Record<string, string> = { tree: "green", lawn: "green", landscap: "green", snow: "green", wash: "sky", window: "sky", roof: "sky", gutter: "sky", concrete: "stone", mason: "stone", paver: "stone", deck: "coast", patio: "coast" };
async function makeDemo(b: any) {
  if (!(await isOwner(b.t))) return json({ error: "Sign in with your owner PIN first." }, 401);
  const clip = (v: unknown, n: number) => String(v ?? "").replace(/[\u0000-\u001f<>]/g, " ").replace(/\s+/g, " ").trim().slice(0, n);
  const business = clip(b.business, 100), trade = clip(b.trade, 40), phone = clip(b.phone, 30), area = clip(b.area, 80) || "South Jersey";
  if (business.length < 2 || trade.length < 2 || phone.replace(/\D/g, "").length < 10) return json({ error: "Add the business name, their trade and a 10-digit phone." }, 400);
  const look = Object.entries(LOOKS).find(([k]) => trade.toLowerCase().includes(k))?.[1] ?? "handy";
  const T = trade.replace(/\b\w/g, (c) => c.toUpperCase());
  const invite = [...crypto.getRandomValues(new Uint8Array(24))].map((x) => x.toString(16).padStart(2, "0")).join("");
  const demo = { business, area, phone, look, theme: 0, headline: `${T} done right in ${area.split(",")[0]}.`, sub: `${T} in ${area} and nearby towns`,
    services: `${T}|Free estimates|Repairs`, email: "", url: "", address: "", source: "facebook-reply" };
  const { error } = await db.from("qn_contracts").insert({ invite, demo });
  if (error) throw new Error(error.message);
  return json({ ok: true, link: `https://hsw365.github.io/queenee/site.html#${invite}` });
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors });
  const url = new URL(req.url);
  try {
    if (req.method === "GET" && url.searchParams.get("a") === "config") { const { id, secret } = await keys(); return json({ ready: !!(id && secret), redirect_uri: REDIRECT, scopes: SCOPES }); }
    if (req.method !== "POST") return json({ error: "Method not allowed" }, 405);
    const b = await req.json().catch(() => ({}));
    if (b.a === "exchange") return await exchange(b);
    if (b.a === "login") return await login(b);
    if (b.a === "save_keys") return await saveKeys(b);
    if (b.a === "status") return await status(b);
    if (b.a === "set_page") return await setPage(b);
    if (b.a === "set_live") return await setLive(b);
    if (b.a === "inbox") return await inbox(b);
    if (b.a === "reply") return await reply(b);
    if (b.a === "make_demo") return await makeDemo(b);
    return json({ error: "Unknown action." }, 400);
  } catch (e) {
    return json({ error: String(e instanceof Error ? e.message : e) }, 500);
  }
});
