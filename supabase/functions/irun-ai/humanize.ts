// iRun Human Writer for the AI gateway: every caption, script, post, email and chat reply iRun Brain writes is
// cleaned so it reads like a person wrote it. Same rules as engine/humanize.py, built on the free MIT humanizer
// from Jake Schincariol's Instagram Agent Skills (engine/igskills): invisible characters out, em dashes and curly
// quotes out, 154 stock AI phrases swapped for plain words. Brand names, book titles, @handles, #hashtags, URLs and
// emails are never touched. JSON answers are cleaned value by value so the JSON stays valid. Code is never touched.
import slop from "./slop.json" with { type: "json" };

type Entry = { find: string; replace: string; family?: string };

const KEEP = new Set(["journey", "landscape", "hack", "realm", "ecosystem", "iconic", "stunning"]);
const OVERRIDES: Record<string, string> = {
  "secret sauce": "edge", "game-changer": "big win", "game-changing": "big", "must-have": "worth having", "level up": "step up",
};
const PROTECT = [
  "HSW365 Media", "HSW365", "Hoodstar365", "HOODSTAR365", "HOODSTARWORLD: THE JOURNEY", "HOODSTARWORLD", "The Journey",
  "Max's Journey", "Max Journey", "Hoodlum Soldier", "Soldier 2 Convict", "Ride Out", "God Who Am I?",
  "Turn Negative Into Positive", "Respect Da Game", "iRun", "iRUN", "CallTwin", "QUEENEE", "SECURED365", "Estimates365",
  "ESTIMATES365", "Klipit", "SpeekZone", "DISPUTE365", "NIL365", "MANGO", "Mango", "Truth Be Told", "TALK365",
  "SENTINEL365", "HSW365studio", "FLIPIT", "CaptureItLive", "Yogo", "Friendy",
];
const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const PROTECT_RE = new RegExp(PROTECT.slice().sort((a, b) => b.length - a.length).map(esc).join("|"), "g");
const SHIELD_RE = /https?:\/\/\S+|www\.\S+|[\w.+-]+@[\w-]+\.[\w.]+|(?<![\w.])[@#][\w.]+/g;

const LEX: { re: RegExp; to: string }[] = ([...(slop as any).phrases, ...(slop as any).words] as Entry[])
  .filter((e) => !KEEP.has(e.find.toLowerCase()))
  .sort((a, b) => b.find.length - a.find.length)
  .map((e) => ({
    re: new RegExp("\\b" + esc(e.find).replace(/ /g, "\\s+") + "\\b", "gi"),
    to: OVERRIDES[e.find.toLowerCase()] ?? e.replace,
  }));

const INVISIBLE = /[\u200B\u200C\u200D\u2060\uFEFF\u00AD\u180E\u061C\u200E\u200F]|[\u{E0000}-\u{E007F}]/gu;
const ODD_SPACE = /[\u00A0\u202F\u2007\u2009\u200A\u2002\u2003]/g;

function matchCase(src: string, rep: string) {
  if (!rep) return rep;
  if (src.length > 1 && src === src.toUpperCase() && /[A-Z]/.test(src)) return rep.toUpperCase();
  if (/^[A-Z]/.test(src)) return rep[0].toUpperCase() + rep.slice(1);
  return rep;
}

/** Plain prose -> human prose. Never throws. */
export function humanizeText(input: string): string {
  if (!input || !/[A-Za-z]/.test(input)) return input;
  try {
    const stash: string[] = [];
    const hold = (m: string) => { stash.push(m); return `\u0001${stash.length - 1}\u0001`; };
    let t = input.replace(SHIELD_RE, hold).replace(PROTECT_RE, hold);
    t = t.replace(/,(?=[ \t]*\n)/g, "\u0002").replace(/\n[ \t]*\n/g, "\n\u0003\n");
    t = t.replace(INVISIBLE, "").replace(ODD_SPACE, " ");
    t = t.replace(/\s*\u2014\s*/g, ", ").replace(/\s*\u2013\s*(?=\d)/g, "-").replace(/\s+\u2013\s+/g, ", ").replace(/\u2013/g, "-");
    t = t.replace(/[\u2018\u2019\u2032]/g, "'").replace(/[\u201C\u201D]/g, '"').replace(/\u2026/g, "...")
      .replace(/\u2022/g, "-").replace(/\u2192/g, "->");
    t = t.replace(/,\s*([,.;:!?])/g, "$1");
    for (const { re, to } of LEX) t = t.replace(re, (m) => matchCase(m, to));
    t = t.replace(/[ \t]{2,}/g, " ")
      .replace(/(^|\n)[ \t]*(?:[,.;:]+[ \t]*)+/g, "$1")
      .replace(/[ \t]+([,.;:!?])/g, "$1")
      .replace(/,\s*([,.;:!?])/g, "$1")
      .replace(/(?<!\.)\.\s*\.(?!\.)/g, ".")
      .replace(/([!?])\s*\./g, "$1");
    // A deleted opener leaves the next sentence starting lower case.
    if (/^[^A-Za-z]*[A-Z]/.test(input)) t = t.replace(/(^|[.!?]\s+|\n)([a-z])/g, (_m, a, b) => a + b.toUpperCase());
    t = t.replace(/\u0003/g, "").replace(/\u0002/g, ",").replace(/\n{3,}/g, "\n\n");
    for (let n = 0; n < 3 && /\u0001\d+\u0001/.test(t); n++) t = t.replace(/\u0001(\d+)\u0001/g, (_m, i) => stash[Number(i)]);
    return t.trim() ? t : input;
  } catch {
    return input;
  }
}

const SKIP_KEYS = /^(url|urls|link|links|href|src|image|images|video|email|emails|to|from|id|ids|code|html|css|js|json|slug|handle|handles|hashtags|tags|keyword|keywords|color|colors|accent|price|prices|phone|date|time|qr|path|file|model)$/i;

function walk(v: unknown, key = ""): unknown {
  if (typeof v === "string") return SKIP_KEYS.test(key) ? v : humanizeText(v);
  if (Array.isArray(v)) return v.map((x) => walk(x, key));
  if (v && typeof v === "object") {
    const o: Record<string, unknown> = {};
    for (const [k, x] of Object.entries(v as Record<string, unknown>)) o[k] = walk(x, k);
    return o;
  }
  return v;
}

const LOOKS_LIKE_CODE = /```|<\s*(html|div|head|body|script|style|section|svg)\b|\bfunction\s*\(|\bconst\s+\w+\s*=|\bimport\s+\w+|\bdef\s+\w+\(|\{\s*"?[\w-]+"?\s*:\s*[^}]*;\s*\}/i;

/** Clean a gateway answer for a job. JSON stays valid; code and HTML are left alone. */
export function humanizeAnswer(text: string, job: string): string {
  if (!text || job === "code" || job === "judge" || job === "vision") return text;
  const m = text.match(/\{[\s\S]*\}|\[[\s\S]*\]/);
  if (m) {
    try {
      const parsed = JSON.parse(m[0]);
      return text.slice(0, m.index) + JSON.stringify(walk(parsed)) + text.slice((m.index ?? 0) + m[0].length);
    } catch { /* not JSON: fall through to prose */ }
  }
  if (LOOKS_LIKE_CODE.test(text)) return text;
  return humanizeText(text);
}
