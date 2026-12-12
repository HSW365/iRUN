// iRun Pinterest connect (pinterest.html). The owner connects a Pinterest business account once, from a phone.
//
//   GET  ?a=config                                  -> {ready, redirect_uri, scopes}  (Pinterest app keys saved?)
//   POST {a:"save_keys", t, app_id, app_secret}     owner only: saves the Pinterest app keys server side
//   POST {a:"login", t, account}                    owner only -> {url} of Pinterest's authorize page (state "pn.<signed>")
//   POST {a:"exchange", code, state}                -> tokens stored in irun_tokens as "pinterest:<account>"
//   POST {a:"status", t}                            owner only: connected accounts, their username and default board
//   POST {a:"boards", t, account}                   owner only: the account's boards
//   POST {a:"set_board", t, account, board_id}      owner only: default board for that account's Pins
//   POST {a:"create_board", t, account, name}       owner only: makes a new board and sets it as the default
//
// Owner token = the HSW365 owner PIN session (owner-pin function, localStorage "hsw_owner").
// Keys come from irun_settings (pinterest_app_id / pinterest_app_secret), or the PINTEREST_APP_ID /
// PINTEREST_APP_SECRET function secrets if those are set. Pinterest API v5.
import { createClient } from "npm:@supabase/supabase-js@2";

const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
const SITE = "https://hsw365.github.io/iRUN/";
const REDIRECT = SITE + "callback.html"; // must match a redirect URI in the Pinterest app exactly
const SCOPES = "boards:read,boards:write,pins:read,pins:write,user_accounts:read";
const API = "https://api.pinterest.com/v5";
const SANDBOX = "https://api-sandbox.pinterest.com/v5";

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
async function keys() {
  const id = Deno.env.get("PINTEREST_APP_ID") || (await setting("pinterest_app_id")) || "";
  const secret = Deno.env.get("PINTEREST_APP_SECRET") || (await setting("pinterest_app_secret")) || "";
  return { id: String(id), secret: String(secret) };
}

// Owner PIN session: "<exp>.<HMAC(token_secret, exp)>", minted by the owner-pin function.
async function isOwner(t: unknown) {
  const [exp, sig] = String(t ?? "").split(".");
  if (!exp || !sig || Number(exp) < Date.now()) return false;
  const { data } = await db.from("owner_pin").select("token_secret").eq("id", 1).maybeSingle();
  if (!data?.token_secret) return false;
  try { return same(fromB64u(sig), await hmac(data.token_secret, exp)); } catch { return false; }
}

async function signState(o: Record<string, unknown>, secret: string) {
  const body = b64u(enc.encode(JSON.stringify(o)));
  return `pn.${body}.${b64u(await hmac(secret, body))}`;
}
async function readState(s: string, secret: string) {
  const [p, body, sig] = String(s ?? "").split(".");
  if (p !== "pn" || !body || !sig) return null;
  try {
    if (!same(fromB64u(sig), await hmac(secret, body))) return null;
    const o = JSON.parse(new TextDecoder().decode(fromB64u(body)));
    return o.exp > Date.now() ? o : null;
  } catch { return null; }
}
const cleanAccount = (a: unknown) => String(a || "hoodstar365").toLowerCase().replace(/^@/, "").replace(/[^a-z0-9_.-]/g, "").slice(0, 40) || "hoodstar365";
const tokenName = (account: string) => `pinterest:${account}`;

async function oauthToken(params: Record<string, string>) {
  const { id, secret } = await keys();
  const r = await fetch(`${API}/oauth/token`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded", Authorization: "Basic " + btoa(`${id}:${secret}`) },
    body: new URLSearchParams(params),
  });
  return await r.json().catch(() => ({}));
}

async function saveTokens(account: string, t: any, keepRefresh = "") {
  const expires = new Date(Date.now() + (Number(t.expires_in) || 2592000) * 1000).toISOString();
  const { error } = await db.from("irun_tokens").upsert({
    name: tokenName(account), value: t.access_token, refresh_value: t.refresh_token || keepRefresh,
    expires_at: expires, updated_at: new Date().toISOString(),
  });
  if (error) throw new Error(error.message);
}

// A working access token for the account, refreshed when it is within a day of expiring.
async function accessToken(account: string) {
  const { data } = await db.from("irun_tokens").select("value,refresh_value,expires_at").eq("name", tokenName(account)).maybeSingle();
  if (!data?.value) throw new Error(`Pinterest isn't connected for @${account} yet.`);
  const soon = !data.expires_at || new Date(data.expires_at).getTime() < Date.now() + 86_400_000;
  if (!soon || !data.refresh_value) return data.value as string;
  const t = await oauthToken({ grant_type: "refresh_token", refresh_token: data.refresh_value, continuous_refresh: "true" });
  if (!t.access_token) return data.value as string;
  await saveTokens(account, t, data.refresh_value);
  return t.access_token as string;
}

// Pinterest call. Writes from an app that only has Trial access are refused in production, so they retry on the sandbox host.
async function pin(account: string, path: string, init: RequestInit = {}) {
  const tok = await accessToken(account);
  const h = { Authorization: `Bearer ${tok}`, "Content-Type": "application/json" };
  let r = await fetch(API + path, { ...init, headers: h });
  let sandbox = false;
  if ((r.status === 401 || r.status === 403) && init.method && init.method !== "GET") {
    const r2 = await fetch(SANDBOX + path, { ...init, headers: h });
    if (r2.ok) { r = r2; sandbox = true; }
  }
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.message || `Pinterest said ${r.status}`);
  return { body, sandbox };
}

async function login(b: any) {
  const { id, secret } = await keys();
  if (!id || !secret) return json({ error: "Save your Pinterest app keys first (step 2)." }, 503);
  if (!(await isOwner(b.t))) return json({ error: "Sign in with your owner PIN first." }, 401);
  const st = { acct: cleanAccount(b.account), n: crypto.randomUUID(), exp: Date.now() + 15 * 60_000 };
  const a = new URL("https://www.pinterest.com/oauth/");
  a.searchParams.set("client_id", id);
  a.searchParams.set("redirect_uri", REDIRECT);
  a.searchParams.set("response_type", "code");
  a.searchParams.set("scope", SCOPES);
  a.searchParams.set("state", await signState(st, secret));
  return json({ url: a.toString() });
}

async function exchange(b: any) {
  const { id, secret } = await keys();
  if (!id || !secret) return json({ error: "Pinterest isn't set up in iRun yet." }, 503);
  const st = await readState(b.state, secret);
  if (!st) return json({ error: "This Pinterest login link expired. Start again." }, 400);
  const code = String(b.code ?? "");
  if (!code) return json({ error: "Pinterest didn't send a login code." }, 400);
  const t = await oauthToken({ grant_type: "authorization_code", code, redirect_uri: REDIRECT, continuous_refresh: "true" });
  if (!t.access_token) return json({ error: t.message || t.error_description || t.error || "Pinterest didn't accept the login." }, 400);
  await saveTokens(st.acct, t);
  let username = "";
  try {
    const u = await fetch(`${API}/user_account`, { headers: { Authorization: `Bearer ${t.access_token}` } });
    username = (await u.json())?.username ?? "";
    if (username) await putSetting(`pinterest_user:${st.acct}`, username);
  } catch { /* username is only for the success screen */ }
  return json({ ok: true, account: st.acct, username, scopes: t.scope ?? "" });
}

async function saveKeys(b: any) {
  if (!(await isOwner(b.t))) return json({ error: "Sign in with your owner PIN first." }, 401);
  const id = String(b.app_id ?? "").trim(), secret = String(b.app_secret ?? "").trim();
  if (!/^[0-9]{5,24}$/.test(id) || !/^[A-Za-z0-9_-]{16,128}$/.test(secret)) return json({ error: "Those don't look like Pinterest app keys. Copy the App ID and App secret key from your app's page." }, 400);
  await putSetting("pinterest_app_id", id);
  await putSetting("pinterest_app_secret", secret);
  return json({ ok: true });
}

async function status(b: any) {
  if (!(await isOwner(b.t))) return json({ error: "Sign in with your owner PIN first." }, 401);
  const { id, secret } = await keys();
  const { data } = await db.from("irun_tokens").select("name,updated_at").like("name", "pinterest:%");
  const connected = [];
  for (const r of data ?? []) {
    const account = r.name.split(":")[1];
    let board = null;
    try { board = JSON.parse(String(await setting(`pinterest_board:${account}`) ?? "null")); } catch { board = null; }
    connected.push({ account, at: r.updated_at ?? null, username: await setting(`pinterest_user:${account}`), board });
  }
  return json({ ready: !!(id && secret), connected });
}

async function boards(b: any) {
  if (!(await isOwner(b.t))) return json({ error: "Sign in with your owner PIN first." }, 401);
  const account = cleanAccount(b.account);
  const { body } = await pin(account, "/boards?page_size=100");
  return json({ boards: (body.items ?? []).map((x: any) => ({ id: x.id, name: x.name, privacy: x.privacy })) });
}

async function setBoard(b: any) {
  if (!(await isOwner(b.t))) return json({ error: "Sign in with your owner PIN first." }, 401);
  const account = cleanAccount(b.account);
  const id = String(b.board_id ?? "");
  if (!/^[0-9]{5,30}$/.test(id)) return json({ error: "Pick a board." }, 400);
  await putSetting(`pinterest_board:${account}`, { id, name: String(b.name ?? "").slice(0, 100) });
  return json({ ok: true });
}

async function createBoard(b: any) {
  if (!(await isOwner(b.t))) return json({ error: "Sign in with your owner PIN first." }, 401);
  const account = cleanAccount(b.account);
  const name = String(b.name ?? "").trim().slice(0, 50);
  if (!name) return json({ error: "Give the board a name." }, 400);
  const { body, sandbox } = await pin(account, "/boards", { method: "POST", body: JSON.stringify({ name, privacy: "PUBLIC" }) });
  await putSetting(`pinterest_board:${account}`, { id: body.id, name: body.name ?? name, sandbox });
  return json({ ok: true, board: { id: body.id, name: body.name ?? name }, sandbox });
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors });
  const url = new URL(req.url);
  const a = url.searchParams.get("a");
  try {
    if (req.method === "GET" && a === "config") { const { id, secret } = await keys(); return json({ ready: !!(id && secret), redirect_uri: REDIRECT, scopes: SCOPES }); }
    if (req.method !== "POST") return json({ error: "Method not allowed" }, 405);
    const b = await req.json().catch(() => ({}));
    if (b.a === "exchange") return await exchange(b);
    if (b.a === "login") return await login(b);
    if (b.a === "save_keys") return await saveKeys(b);
    if (b.a === "status") return await status(b);
    if (b.a === "boards") return await boards(b);
    if (b.a === "set_board") return await setBoard(b);
    if (b.a === "create_board") return await createBoard(b);
    return json({ error: "Unknown action." }, 400);
  } catch (e) {
    return json({ error: String(e instanceof Error ? e.message : e) }, 500);
  }
});
