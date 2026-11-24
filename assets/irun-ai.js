/* Shared iRun AI client. All browser AI requests pass through the iRun gateway.
   Signed in = the owner PIN session (owner-login.js, verified again by the gateway) or the older owner key. */
(() => {
  const ENDPOINT = "https://lsxdlmrjrcivxwgfkpop.supabase.co/functions/v1/irun-ai";
  window.IRUN_AI = async ({ system, messages, max = 3500, onText, signal }) => {
    let owner = "", token = "";
    try { owner = localStorage.getItem("irun_owner") || ""; } catch {}
    // Owner PIN session from owner-login.js (re-checked by irun-ai with the owner-pin service).
    if (window.HSW_OWNER === true && window.HSW_OWNER_TOKEN) token = String(window.HSW_OWNER_TOKEN);
    else { try { token = localStorage.getItem("hsw_owner") || ""; } catch {} }
    if (!owner && !token) {
      if (typeof window.HSW_OWNER_OPEN === "function") window.HSW_OWNER_OPEN();
      throw new Error("Sign in to iRun first: tap Owner login and enter your PIN.");
    }
    let response;
    try {
      response = await fetch(ENDPOINT, {
        method: "POST",
        signal,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ owner, token, ...(token ? { owner_token: token } : {}), system, messages, max_tokens: max })
      });
    } catch (error) {
      if (error && error.name === "AbortError") throw error;
      throw new Error("Could not reach the iRun AI server. Check your connection or the Supabase Edge Function deployment, then retry.");
    }
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const status = data.provider_status || response.status;
      if (status === 429) throw new Error("iRun AI is temporarily rate-limited or the provider account has reached its usage limit. Check the server-side AI provider quota, then retry.");
      throw new Error(data.error || `iRun AI request failed (${response.status}).`);
    }
    const text = String(data.text || "");
    if (!text.trim()) throw new Error("iRun AI returned an empty response. Try again.");
    if (typeof onText === "function") onText(text);
    return text;
  };
})();
