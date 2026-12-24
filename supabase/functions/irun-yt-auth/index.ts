// iRun YouTube agents: channel connect + approvals (youtube.html). Works the same from an iPhone or a PC.
//
//   GET  ?a=config                                   -> {ready, redirect_uri, origin, channels}
//   POST {a:"save_keys", t, client_id, client_secret} owner only: Google OAuth client (Web application) saved server side
//   POST {a:"login", t, account}                     owner only -> {url} Google sign-in for that channel (state "yt.<signed>")
//   POST {a:"exchange", code, state}                 -> refresh token kept server side as irun_tokens "ytagent:<account>"
//   POST {a:"status", t}                             owner only: per channel: connected, which channel Google gave, approvals
//   POST {a:"approve", t, account, ids, on}          owner only: his yes (or taking it back) for items to go public
//   POST {a:"set_autoreply", t, account, on}         owner only: comment replies post by themselves, or stay drafts
//
// Every button on the page always responds: missing keys or PIN come back as a plain message, never a locked button.
// The connected channel must be the expected one (channel id check) or the engine uploads nothing.
import { createClient } from "npm:@supabase/supabase-js@2";

const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
const SITE = "https://hsw365.github.io/iRUN/";
const REDIRECT = SITE + "callback.html";
const SCOPES = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly https://www.googleapis.com/auth/youtube.force-ssl";
const CHANNELS: Record<string, { id: string; handle: string }> = {
  hsw365media01: { id: "UCINQ0DRCUbI72e-2N_TlraQ", handle: "@HSW365MEDIA01" },
  hoodstar365: { id: "UCTz6a3sFfvLiAVRJzAqZRKw", handle: "@HOODSTAR365" },
  easeyourmind: { id: "UCQTSSA4zuZmPGbQmlK5yPQA", handle: "@easeyourmind" },
};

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
const parse = (v: unknown, d: any) => { try { return v ? JSON.parse(String(v)) : d; } catch { return d; } };
async function keys() {
  const id = Deno.env.get("YOUTUBE_CLIENT_ID") || (await setting("youtube_client_id")) || "";
  const secret = Deno.env.get("YOUTUBE_CLIENT_SECRET") || (await setting("youtube_client_secret")) || "";
  return { id: String(id), secret: String(secret) };
}

async function isOwner(t: unknown) {
  const [exp, sig] = String(t ?? "").split(".");
  if (!exp || !sig || Number(exp) < Date.now()) return false;
  const { data } = await db.from("owner_pin").select("token_secret").eq("id", 1).maybeSingle();
  if (!data?.token_secret) return false;
  try { return same(fromB64u(sig), await hmac(data.token_secret, exp)); } catch { return false; }
}
async function stateSecret() {
  const { data } = await db.from("owner_pin").select("token_secret").eq("id", 1).maybeSingle();
  return String(data?.token_secret || Deno.env.get("SUPABASE_SERVICE_ROLE_KEY"));
}
async function signState(o: Record<string, unknown>) {
  const body = b64u(enc.encode(JSON.stringify(o)));
  return `yt.${body}.${b64u(await hmac(await stateSecret(), body))}`;
}
async function readState(s: string) {
  const [p, body, sig] = String(s ?? "").split(".");
  if (p !== "yt" || !body || !sig) return null;
  try {
    if (!same(fromB64u(sig), await hmac(await stateSecret(), body))) return null;
    const o = JSON.parse(new TextDecoder().decode(fromB64u(body)));
    return o.exp > Date.now() ? o : null;
  } catch { return null; }
}
const account = (a: unknown) => {
  const k = String(a || "").toLowerCase().replace(/^@/, "");
  return CHANNELS[k] ? k : "";
};
const PIN = "Sign in with your owner PIN first. Tap the Owner login button, type your PIN, then tap this again.";

async function saveKeys(b: any) {
  if (!(await isOwner(b.t))) return json({ error: PIN }, 401);
  const id = String(b.client_id ?? "").trim().replace(/\s/g, "");
  const secret = String(b.client_secret ?? "").trim().replace(/\s/g, "");
  if (!/\.apps\.googleusercontent\.com$/.test(id)) return json({ error: "The Client ID ends with .apps.googleusercontent.com. Copy it from Google Cloud > Clients > your iRun client." }, 400);
  if (secret.length < 15) return json({ error: "Paste the Client secret too (it usually starts with GOCSPX-)." }, 400);
  // Google checks the pair: a made-up code gives invalid_grant for a good client, invalid_client for a bad one.
  const r = await fetch("https://oauth2.googleapis.com/token", {
    method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ client_id: id, client_secret: secret, code: "check", grant_type: "authorization_code", redirect_uri: REDIRECT }),
  });
  const j = await r.json().catch(() => ({}));
  if (j.error === "invalid_client" || j.error === "unauthorized_client") return json({ error: "Google didn't accept that Client ID and secret together. Copy both again from the same client." }, 400);
  await putSetting("youtube_client_id", id);
  await putSetting("youtube_client_secret", secret);
  return json({ ok: true });
}

async function login(b: any) {
  if (!(await isOwner(b.t))) return json({ error: PIN }, 401);
  const acct = account(b.account);
  if (!acct) return json({ error: "Pick a channel." }, 400);
  const { id } = await keys();
  if (!id) return json({ error: "Paste your Google Client ID and secret in step 2 first.", need: "keys" }, 400);
  const a = new URL("https://accounts.google.com/o/oauth2/v2/auth");
  a.searchParams.set("client_id", id);
  a.searchParams.set("redirect_uri", REDIRECT);
  a.searchParams.set("response_type", "code");
  a.searchParams.set("access_type", "offline");
  a.searchParams.set("prompt", "consent select_account");
  a.searchParams.set("include_granted_scopes", "true");
  a.searchParams.set("scope", SCOPES);
  a.searchParams.set("state", await signState({ acct, n: crypto.randomUUID(), exp: Date.now() + 20 * 60_000 }));
  return json({ url: a.toString() });
}

async function exchange(b: any) {
  const st = await readState(b.state);
  if (!st) return json({ error: "This Google sign-in link expired. Go back and tap Connect again." }, 400);
  const { id, secret } = await keys();
  const code = String(b.code ?? "");
  if (!code) return json({ error: "Google didn't send a sign-in code." }, 400);
  const r = await fetch("https://oauth2.googleapis.com/token", {
    method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ client_id: id, client_secret: secret, code, grant_type: "authorization_code", redirect_uri: REDIRECT }),
  });
  const tok = await r.json().catch(() => ({}));
  if (!tok.access_token) return json({ error: "Google said: " + (tok.error_description || tok.error || r.status) }, 400);
  const me = await fetch("https://www.googleapis.com/youtube/v3/channels?part=id,snippet&mine=true", { headers: { Authorization: `Bearer ${tok.access_token}` } }).then((x) => x.json()).catch(() => ({}));
  const ch = (me.items ?? [])[0];
  const want = CHANNELS[st.acct];
  const info = { id: ch?.id ?? "", title: ch?.snippet?.title ?? "", handle: ch?.snippet?.customUrl ?? "", ok: ch?.id === want.id, at: new Date().toISOString() };
  const refresh = tok.refresh_token || (await db.from("irun_tokens").select("refresh_value").eq("name", `ytagent:${st.acct}`).maybeSingle()).data?.refresh_value;
  if (!refresh) return json({ error: "Google didn't give iRun a lasting login. Tap Connect again and allow every box." }, 400);
  const { error } = await db.from("irun_tokens").upsert({ name: `ytagent:${st.acct}`, value: tok.access_token, refresh_value: refresh, expires_at: null, updated_at: new Date().toISOString() });
  if (error) return json({ error: error.message }, 500);
  await putSetting(`yt_channel:${st.acct}`, info);
  return json({ ok: true, account: st.acct, channel: info.title, handle: info.handle, right: info.ok, want: want.handle });
}

async function status(b: any) {
  if (!(await isOwner(b.t))) return json({ error: PIN, owner: false }, 401);
  const { id, secret } = await keys();
  const out: Record<string, unknown> = {};
  for (const k of Object.keys(CHANNELS)) {
    const { data: tok } = await db.from("irun_tokens").select("updated_at").eq("name", `ytagent:${k}`).maybeSingle();
    out[k] = {
      connected: !!tok, connected_at: tok?.updated_at ?? null,
      channel: parse(await setting(`yt_channel:${k}`), null),
      approved: parse(await setting(`yt_approved:${k}`), []),
      autoreply: String(await setting(`yt_autoreply:${k}`) ?? "") === "true",
    };
  }
  return json({ owner: true, ready: !!(id && secret), channels: out });
}

async function approve(b: any) {
  if (!(await isOwner(b.t))) return json({ error: PIN }, 401);
  const acct = account(b.account);
  if (!acct) return json({ error: "Pick a channel." }, 400);
  const ids: string[] = (Array.isArray(b.ids) ? b.ids : []).map((x: unknown) => String(x).slice(0, 40)).filter(Boolean);
  if (!ids.length) return json({ error: "Nothing picked." }, 400);
  const cur: string[] = parse(await setting(`yt_approved:${acct}`), []);
  const next = b.on === false ? cur.filter((x) => !ids.includes(x)) : [...cur, ...ids.filter((x) => !cur.includes(x))];
  await putSetting(`yt_approved:${acct}`, next);
  await putSetting(`yt_approved_at:${acct}`, new Date().toISOString());
  return json({ ok: true, approved: next });
}

async function setAutoreply(b: any) {
  if (!(await isOwner(b.t))) return json({ error: PIN }, 401);
  const acct = account(b.account);
  if (!acct) return json({ error: "Pick a channel." }, 400);
  await putSetting(`yt_autoreply:${acct}`, b.on === true ? "true" : "false");
  return json({ ok: true, autoreply: b.on === true });
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors });
  const url = new URL(req.url);
  try {
    if (req.method === "GET" && url.searchParams.get("a") === "config") {
      const { id, secret } = await keys();
      return json({ ready: !!(id && secret), redirect_uri: REDIRECT, origin: "https://hsw365.github.io", channels: CHANNELS });
    }
    if (req.method !== "POST") return json({ error: "Method not allowed" }, 405);
    const b = await req.json().catch(() => ({}));
    if (b.a === "exchange") return await exchange(b);
    if (b.a === "login") return await login(b);
    if (b.a === "save_keys") return await saveKeys(b);
    if (b.a === "status") return await status(b);
    if (b.a === "approve") return await approve(b);
    if (b.a === "set_autoreply") return await setAutoreply(b);
    return json({ error: "Unknown action." }, 400);
  } catch (e) {
    return json({ error: String(e instanceof Error ? e.message : e) }, 500);
  }
});
