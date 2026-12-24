/* iRun Instagram tools for the browser: the hook scorer and caption linter from Jake Schincariol's MIT Instagram
   Agent Skills (engine/igskills/skills/ig-reel/hookscore.py, ig-caption/caption.py), ported to JS so
   igagents.html scores every hook and lints every caption the agents write, the same way the engines do.
   IG_HOOK(text) -> {score, verdict, flags, checks}      IG_CAPTION(text, keywords[]) -> {verdict, visible, checks} */
(() => {
  const WORD = /[A-Za-z0-9$%'’-]+/g;
  const NUM = /\$\s?\d[\d,]*(?:\.\d+)?|\b\d[\d,]*(?:\.\d+)?\s?(?:%|k\b|x\b|hrs?\b|hours?\b|mins?\b|minutes?\b|days?\b|weeks?\b|months?\b|years?\b)?/gi;
  const PROPER = /\b[A-Z][a-z]{2,}\b/g;
  const set = (s) => new Set(s.split(" "));
  const SPOKEN = set("zero two three four five six seven eight nine ten eleven twelve fifteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million billion dozen half twice triple");
  const MONEY = set("dollars dollar bucks grand percent cents millionaire billionaire revenue profit salary rent");
  const STAKES = set("stop never wrong mistake mistakes lost lose losing cost costs broke broken failed failure fail nobody no not don't dont doesn't didn't can't won't quit quitting fired deleted delete killed kills kill replaced replaces cut beat free paid charged hired saved first banned illegal worst hate hated wasted waste scam lie lied lying truth secret hidden stole stolen before until instead but except unless problem risk danger warning regret wish should shouldn't still already only without versus vs actually");
  const WEAK = ["so", "ok", "okay", "hey", "hi", "hello", "guys", "yo", "alright", "welcome", "today", "basically", "honestly", "look", "listen", "um", "just", "let", "lets", "let's", "i wanted", "i want", "one of", "have you", "did you", "do you", "are you", "in this", "in today", "the thing", "a lot", "there is", "there are", "this is", "it is", "as a", "when it", "if you've", "you know"];
  const IMPER = set("stop steal copy delete try watch read save use build make write send take start quit never always don't dont do put run check");
  const BREAKERS = [
    [/^\s*(?:stop scrolling|don'?t scroll)/i, "Opens with \"stop scrolling\""],
    [/\b(?:in (?:this|today'?s) (?:video|reel)|i'?m going to show you|i'?ll show you how)\b/i, "Video preamble"],
    [/^\s*(?:hey |hi |what'?s up |welcome )/i, "Greeting"],
    [/(?:^|\s)#\w+/, "Hashtag in the hook"],
    [/[\u{1F300}-\u{1FAFF}\u2600-\u27BF]/u, "Emoji in the hook"],
  ];
  const clamp = (n) => Math.max(0, Math.min(100, n));
  const words = (t) => (t.replace(/(?<=\d),(?=\d)/g, "").match(WORD) || []);
  const low = (t) => words(t).map((w) => w.toLowerCase().replace(/^['’]+|['’]+$/g, "").replace(/’/g, "'"));

  function length(t) {
    const n = words(t).length;
    let s = n >= 5 && n <= 12 ? 100 : n < 5 ? 100 - (5 - n) * 20 : 100 - (n - 12) * 11;
    if (t.trim().length > 60) s -= 12;
    return [clamp(s), `${n} words`];
  }
  function specific(t) {
    const nums = (t.match(NUM) || []).filter((x) => x.trim());
    const props = new Set((t.match(PROPER) || []).filter((_, i) => i > 0 || !/^[A-Z]/.test(t.trim())));
    const spoken = low(t).filter((w) => SPOKEN.has(w) || MONEY.has(w));
    const hits = nums.length + props.size + spoken.length;
    return [hits ? clamp(45 + hits * 30) : 15, `${hits} concrete marker(s)`];
  }
  function stakes(t) {
    const m = new Set(low(t).filter((w) => STAKES.has(w)));
    if (/\$\s?\d/.test(t)) m.add("a price");
    return [m.size === 0 ? 20 : m.size === 1 ? 70 : 100, `${m.size} tension marker(s)`];
  }
  function front(t) {
    const w = words(t), l = low(t);
    if (!w.length) return [0, "empty"];
    const opener = l.slice(0, 2).join(" ");
    const weak = WEAK.find((x) => opener.startsWith(x) || l[0] === x);
    let pay = -1;
    for (let i = 0; i < l.length; i++) {
      if (STAKES.has(l[i]) || SPOKEN.has(l[i]) || MONEY.has(l[i]) || /^\$?\d/.test(w[i]) || (i && /^[A-Z][a-z]{2,}$/.test(w[i]))) { pay = i; break; }
    }
    const base = pay < 0 ? 30 : pay <= 3 ? 100 : pay <= 6 ? 70 : 40;
    return [clamp(base - (weak ? 30 : 0)), pay < 0 ? "no payload word" : `payload at word ${pay + 1}`];
  }
  function address(t) {
    const l = low(t);
    if (/\b(you|your|you're|youre|yourself)\b/i.test(t)) return [100, "speaks to the viewer"];
    if (l.length && IMPER.has(l[0])) return [90, "imperative opener"];
    if (/\b(i|my|me|we|our)\b/i.test(t)) return [70, "first person"];
    return [35, "nobody in the room"];
  }
  window.IG_HOOK = (text) => {
    const checks = { LENGTH: length(text), SPECIFICITY: specific(text), STAKES: stakes(text), FRONTLOAD: front(text), ADDRESS: address(text) };
    const flags = BREAKERS.filter(([re]) => re.test(text)).map(([, m]) => m);
    const sc = Object.values(checks).map((c) => c[0]);
    const mean = sc.reduce((a, b) => a + b, 0) / sc.length;
    const score = Math.round(clamp(mean * 0.6 + Math.min(...sc) * 0.4 - flags.length * 15));
    const verdict = score >= 70 && Math.min(...sc) >= 55 && !flags.length ? "STRONG" : score >= 50 ? "OK" : "WEAK";
    return { score, verdict, flags, checks };
  };

  const DEAD = new Set(["#fyp", "#foryou", "#foryoupage", "#viral", "#explorepage", "#explore", "#trending"]);
  window.IG_CAPTION = (text, keywords = []) => {
    const t = String(text || "").trim(), checks = [];
    const add = (check, status, detail) => checks.push({ check, status, detail });
    const tags = t.match(/(?:^|\s)#\w+/g) || [];
    const visible = t.slice(0, 125);
    add("LENGTH", t.length > 2200 ? "FAIL" : "PASS", `${t.length} of 2,200 characters`);
    add("FIRST LINE", /^\s*(hey|hi|hello|#)/i.test(t) ? "FAIL" : "PASS", t.length > 125 ? "cut at 125 characters" : "fits before the cut");
    add("HASHTAGS", tags.length > 5 ? "FAIL" : "PASS", `${tags.length} of 5 allowed`);
    const dead = tags.map((x) => x.trim().toLowerCase()).filter((x) => DEAD.has(x));
    if (dead.length) add("FILLER TAGS", "FAIL", dead.join(" "));
    if (/https?:\/\/|www\./i.test(t)) add("LINK", "WARN", "links are not clickable in captions: bio, first comment or QR");
    const asks = [/\bcomment\b/i, /\bsave\b/i, /\bdm\b|\bmessage me\b/i, /\bscan\b/i, /\blink in bio\b/i].filter((re) => re.test(t)).length;
    add("ONE ASK", asks > 1 ? "WARN" : asks ? "PASS" : "WARN", asks ? `${asks} ask(s)` : "no ask");
    const kw = keywords.map((k) => k.trim()).filter(Boolean);
    if (kw.length) {
      const miss = kw.filter((k) => !t.toLowerCase().includes(k.toLowerCase()));
      add("SEARCH TERMS", miss.length ? (miss.length < kw.length ? "WARN" : "FAIL") : "PASS", miss.length ? `missing: ${miss.join(", ")}` : "all present");
    }
    const verdict = checks.some((c) => c.status === "FAIL") ? "FIX" : checks.some((c) => c.status === "WARN") ? "REVIEW" : "READY";
    return { verdict, visible, checks };
  };
})();
