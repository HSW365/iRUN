// iRun TikTok connect (tiktok.html). Lets the owner connect a TikTok account from a phone, no PC script.
//
//   GET  ?a=config                         -> {ready}  (TikTok app keys saved?)
//   POST {a:"save_keys", t, client_key, client_secret}   owner only: saves the TikTok app keys server side
//   POST {a:"login", t, account}          owner only -> {url} of TikTok's authorize page. Redirect URI is callback.html, state is "tt.<signed>".
//   POST {a:"exchange", code, state}       -> tokens stored in irun_tokens ("tiktok:<account>"), engine posts with them
//   POST {a:"status", t}                   owner only: which iRun accounts have TikTok connected
//
// Owner token = the HSW365 owner PIN session (owner-pin function, localStorage "hsw_owner").
// Keys come from irun_settings (tiktok_client_key / tiktok_client_secret), or the TIKTOK_CLIENT_KEY /
// TIKTOK_CLIENT_SECRET function secrets if those are set.
import { createClient } from "npm:@supabase/supabase-js@2";

const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
const SITE = "https://hsw365.github.io/iRUN/";
const REDIRECT = SITE + "callback.html"; // must match the redirect URI in the TikTok developer app exactly
const MAIN = "hsw365media"; // legacy id: its token row is plain "tiktok"
const SCOPES = "user.info.basic,video.publish,video.upload";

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
async function keys() {
  const ck = Deno.env.get("TIKTOK_CLIENT_KEY") || (await setting("tiktok_client_key")) || "";
  const cs = Deno.env.get("TIKTOK_CLIENT_SECRET") || (await setting("tiktok_client_secret")) || "";
  return { ck: String(ck), cs: String(cs) };
}

// Owner PIN session: "<exp>.<HMAC(token_secret, exp)>", minted by the owner-pin function.
async function isOwner(t: unknown) {
  const [exp, sig] = String(t ?? "").split(".");
  if (!exp || !sig || Number(exp) < Date.now()) return false;
  const { data } = await db.from("owner_pin").select("token_secret").eq("id", 1).maybeSingle();
  if (!data?.token_secret) return false;
  return same(fromB64u(sig), await hmac(data.token_secret, exp));
}

async function signState(o: Record<string, unknown>, cs: string) {
  const body = b64u(enc.encode(JSON.stringify(o)));
  return `tt.${body}.${b64u(await hmac(cs, body))}`;
}
async function readState(s: string, cs: string) {
  const [p, body, sig] = String(s ?? "").split(".");
  if (p !== "tt" || !body || !sig || !same(fromB64u(sig), await hmac(cs, body))) return null;
  const o = JSON.parse(new TextDecoder().decode(fromB64u(body)));
  return o.exp > Date.now() ? o : null;
}
const tokenName = (account: string) => (account === MAIN ? "tiktok" : `tiktok:${account}`);

async function login(b: any) {
  const { ck, cs } = await keys();
  if (!ck || !cs) return json({ error: "Save your TikTok app keys first (step 2)." }, 503);
  if (!(await isOwner(b.t))) return json({ error: "Sign in with your owner PIN first." }, 401);
  const account = String(b.account || "hoodstar365").toLowerCase().replace(/[^a-z0-9_.-]/g, "");
  const st = { acct: account, n: crypto.randomUUID(), exp: Date.now() + 15 * 60_000 };
  const a = new URL("https://www.tiktok.com/v2/auth/authorize/");
  a.searchParams.set("client_key", ck);
  a.searchParams.set("scope", SCOPES);
  a.searchParams.set("response_type", "code");
  a.searchParams.set("redirect_uri", REDIRECT);
  a.searchParams.set("state", await signState(st, cs));
  a.searchParams.set("disable_auto_auth", "1");
  return json({ url: a.toString() });
}

async function exchange(b: any) {
  const { ck, cs } = await keys();
  if (!ck || !cs) return json({ error: "TikTok isn't set up in iRun yet." }, 503);
  const st = await readState(b.state, cs);
  if (!st) return json({ error: "This TikTok login link expired. Start again." }, 400);
  const code = String(b.code ?? "");
  if (!code) return json({ error: "TikTok didn't send a login code." }, 400);
  const r = await fetch("https://open.tiktokapis.com/v2/oauth/token/", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ client_key: ck, client_secret: cs, code, grant_type: "authorization_code", redirect_uri: REDIRECT }),
  });
  const t = await r.json().catch(() => ({}));
  if (!t.access_token || !t.refresh_token) return json({ error: t.error_description || t.error || "TikTok didn't accept the login." }, 400);
  let name = "";
  try {
    const u = await fetch("https://open.tiktokapis.com/v2/user/info/?fields=open_id,display_name", { headers: { Authorization: `Bearer ${t.access_token}` } });
    name = (await u.json())?.data?.user?.display_name ?? "";
  } catch { /* name is only for the success screen */ }
  const expires = new Date(Date.now() + (Number(t.expires_in) || 86400) * 1000).toISOString();
  const { error } = await db.from("irun_tokens").upsert({ name: tokenName(st.acct), value: t.access_token, refresh_value: t.refresh_token, expires_at: expires, updated_at: new Date().toISOString() });
  if (error) return json({ error: error.message }, 500);
  return json({ ok: true, account: st.acct, display_name: name, scopes: t.scope ?? "" });
}

async function saveKeys(b: any) {
  if (!(await isOwner(b.t))) return json({ error: "Sign in with your owner PIN first." }, 401);
  const ck = String(b.client_key ?? "").trim(), cs = String(b.client_secret ?? "").trim();
  if (!/^[A-Za-z0-9_-]{8,64}$/.test(ck) || !/^[A-Za-z0-9_-]{16,128}$/.test(cs)) return json({ error: "Those don't look like TikTok app keys. Copy the Client key and Client secret from your app's page." }, 400);
  for (const [key, value] of [["tiktok_client_key", ck], ["tiktok_client_secret", cs]]) {
    const { error } = await db.from("irun_settings").upsert({ key, value });
    if (error) return json({ error: error.message }, 500);
  }
  return json({ ok: true });
}

async function status(b: any) {
  if (!(await isOwner(b.t))) return json({ error: "Sign in with your owner PIN first." }, 401);
  const { data } = await db.from("irun_tokens").select("name,updated_at").like("name", "tiktok%");
  const { ck, cs } = await keys();
  return json({ ready: !!(ck && cs), connected: (data ?? []).map((r: any) => ({ account: r.name === "tiktok" ? MAIN : r.name.split(":")[1], at: r.updated_at ?? null })) });
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors });
  const url = new URL(req.url);
  const a = url.searchParams.get("a");
  try {
    if (req.method === "GET" && a === "config") { const { ck, cs } = await keys(); return json({ ready: !!(ck && cs), redirect_uri: REDIRECT, scopes: SCOPES }); }
    if (req.method !== "POST") return json({ error: "Method not allowed" }, 405);
    const b = await req.json().catch(() => ({}));
    if (b.a === "exchange") return await exchange(b);
    if (b.a === "login") return await login(b);
    if (b.a === "save_keys") return await saveKeys(b);
    if (b.a === "status") return await status(b);
    return json({ error: "Unknown action." }, 400);
  } catch (e) {
    return json({ error: String(e instanceof Error ? e.message : e) }, 500);
  }
});
