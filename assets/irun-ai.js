/* Shared iRun AI client. All browser AI requests pass through iRun Brain (the irun-ai gateway), which routes each
   job to the best model for it and, for important work, has several top models answer and a judge merge them.
   Signed in = the owner PIN session (owner-login.js, verified again by the gateway). PIN only.
   IRUN_AI({system, messages, max, job?, team?})  -> final text (job: write|sales|script|caption|code|plan|chat)
   IRUN_BRAIN({system, messages, max, job?, team?, show_work?}) -> full result {text, model, job, mode, team, judge, answers}
   IRUN_BRAIN_IMAGE({prompt, n?, width?, height?}) -> {images, best, why, prompt}
   IRUN_BRAIN_STATUS() -> live roster of models and routes */
(() => {
  const ENDPOINT = "https://lsxdlmrjrcivxwgfkpop.supabase.co/functions/v1/irun-ai";
  const call = async (payload, signal) => {
    let owner = "", token = "";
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
        body: JSON.stringify({ owner, token, ...(token ? { owner_token: token } : {}), ...payload })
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
    return data;
  };
  window.IRUN_BRAIN = async ({ system, messages, max = 3500, job, team, show_work, signal }) => {
    const data = await call({ system, messages, max_tokens: max, ...(job ? { job } : {}), ...(team !== undefined ? { team } : {}), ...(show_work ? { show_work: true } : {}) }, signal);
    if (!String(data.text || "").trim()) throw new Error("iRun AI returned an empty response. Try again.");
    return data;
  };
  window.IRUN_AI = async ({ system, messages, max = 3500, onText, signal, job, team }) => {
    const data = await window.IRUN_BRAIN({ system, messages, max, job, team, signal });
    const text = String(data.text || "");
    if (typeof onText === "function") onText(text);
    return text;
  };
  window.IRUN_BRAIN_IMAGE = async ({ prompt, n = 3, width = 1024, height = 1024, raw = false, signal }) =>
    call({ a: "image", prompt, n, width, height, raw }, signal);
  window.IRUN_BRAIN_STATUS = async () => {
    const r = await fetch(ENDPOINT, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ a: "status" }) });
    return r.json();
  };
})();
