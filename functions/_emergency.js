const AUTO_KEY = "krr:emergency-outage:auto:v1";
const MANUAL_KEY = "krr:emergency-outage:manual:v1";
const SOURCE_CHANNEL = "https://t.me/s/dtek_ua";
const SOURCE_NAME = "ДТЕК · офіційний канал @dtek_ua";
const CACHE_MS = 90 * 1000;
const AUTO_MAX_AGE_MS = 48 * 60 * 60 * 1000;
const DEFAULT_TITLE = "Увага! Екстрені відключення";
const DEFAULT_MESSAGE = "Графік відключень тимчасово не діє. Можливі відключення поза опублікованим графіком.";

function decodeEntities(value) {
  return String(value || "")
    .replace(/&nbsp;|&#160;/gi, " ").replace(/&amp;/gi, "&")
    .replace(/&quot;/gi, '"').replace(/&#39;|&apos;/gi, "'")
    .replace(/&lt;/gi, "<").replace(/&gt;/gi, ">")
    .replace(/&#x([0-9a-f]+);/gi, (_, hex) => String.fromCodePoint(parseInt(hex, 16)))
    .replace(/&#(\d+);/g, (_, decimal) => String.fromCodePoint(Number(decimal)));
}

function htmlToText(value) {
  return decodeEntities(String(value || "")
    .replace(/<br\s*\/?>/gi, "\n")
    .replace(/<\/(?:p|div|li|blockquote)>/gi, "\n")
    .replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, " ")
    .replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, " ")
    .replace(/<[^>]+>/g, " "))
    .replace(/\r/g, "").replace(/[ \t\f\v]+/g, " ")
    .replace(/ *\n */g, "\n").replace(/\n{3,}/g, "\n\n").trim();
}

function extractTelegramPosts(html) {
  const source = String(html || "");
  const wrapPattern = /<div\b[^>]*class=["'][^"']*\btgme_widget_message_wrap\b[^"']*["'][^>]*>([\s\S]*?)(?=<div\b[^>]*class=["'][^"']*\btgme_widget_message_wrap\b|$)/gi;
  const posts = [];
  let match;
  while ((match = wrapPattern.exec(source))) {
    const block = match[1];
    const postMatch = block.match(/\bdata-post=["']dtek_ua\/(\d+)["']/i);
    if (!postMatch) continue;
    const textMatch = block.match(/<div\b[^>]*class=["'][^"']*\btgme_widget_message_text\b[^"']*["'][^>]*>([\s\S]*?)<\/div>/i);
    if (!textMatch) continue;
    const timeMatch = block.match(/<time\b[^>]*datetime=["']([^"']+)["']/i);
    const publishedAt = timeMatch ? Date.parse(timeMatch[1]) : NaN;
    if (!Number.isFinite(publishedAt)) continue;
    const id = postMatch[1];
    posts.push({ id, text: htmlToText(textMatch[1]), publishedAt, url: "https://t.me/dtek_ua/" + id });
  }
  return posts.sort((a, b) => b.publishedAt - a.publishedAt);
}

function classifyEmergencyPost(post) {
  const raw = String(post?.text || "");
  const text = raw.toLowerCase().replace(/[’‘´]/g, "'").replace(/ё/g, "е").replace(/\u00a0/g, " ");
  const regionMention = /дніпропетровщин|дніпропетровськ.{0,35}област/.test(text);
  const krMention = /крив(?:ий|ого|ому|им)\s*р(?:іг|огу|озі|огом)|криворізьк.{0,35}(?:район|громад|територ|област|міст)?/.test(text);
  const emergencyMention = /екстрен[а-яіїєґ]{0,24}\s+відключ|відключ[а-яіїєґ]{0,24}\s+екстрен/.test(text);
  const cancellation = /екстрен[а-яіїєґ]{0,24}\s+відключ[а-яіїєґ]{0,30}\s+(?:скасован|не застосов|припинен|відмінен)|(?:екстрен[а-яіїєґ]{0,24}\s+)?відключенн[а-яіїєґ]*\s+(?:скасовано|скасовані|припинено|відмінено)|(?:повертаємось|повертаємося|повернення)\s+до\s+(?:(?:індивідуальн|стабілізаційн|звичайн)[а-яіїєґ]*\s+)?графік|графіки\s+(?:знову\s+)?діють/.test(text);
  const explanatory = /що\s+таке|що\s+означають|пояснюємо|чому\s+(?:застосовують|діють|є)\s+екстрен/.test(text);
  const activation = emergencyMention && !cancellation && !explanatory;
  if (!regionMention && !krMention) return null;
  if (!emergencyMention && !cancellation) return null;

  const wholeRegion = /по\s+всій\s+(?:(?:дніпропетровській|дніпропетровщині)\s+)?област|на\s+всій\s+території\s+(?:дніпропетровської\s+)?област/.test(text);
  const partialPhrase = /(?:у|в)\s+частин[іи]\s+(?:дніпропетровщин|дніпропетровськ.{0,25}област)|частков(?:о|і)\s+(?:у|в)?\s*(?:крив|дніпропетров)/.test(text);
  const otherCityMention = /(?:^|[^а-яіїєґ])(?:дніпрі|дніпро(?!петров))|дніпровськ[а-яіїєґ]*\s+район|самар[а-яіїєґ]*|павлоград[а-яіїєґ]*|кам'янськ[а-яіїєґ]*|камянськ[а-яіїєґ]*|нікопол[а-яіїєґ]*|марган[а-яіїєґ]*|покров[а-яіїєґ]*|жовті\s+води|синельник[а-яіїєґ]*|тернівк[а-яіїєґ]*|верхньодніпровськ[а-яіїєґ]*/.test(text);
  const isPartialList = partialPhrase || (!wholeRegion && otherCityMention && !krMention);
  const scope = krMention ? "kryvyi_rih" : (wholeRegion || (regionMention && !isPartialList) ? "region" : "other_cities");
  const appliesToKryvyiRih = scope === "region" || scope === "kryvyi_rih";
  const status = cancellation ? "inactive" : activation ? "active" : "unknown";
  if (status === "unknown") return null;

  return {
    status,
    appliesToKryvyiRih: status === "active" && appliesToKryvyiRih,
    scope,
    scopeLabel: scope === "region" ? "Уся Дніпропетровська область" :
      scope === "kryvyi_rih" ? "Кривий Ріг / Криворізький район" :
      "Окремі міста/райони без підтвердження для Кривого Рогу",
    source: SOURCE_NAME,
    sourceUrl: post.url,
    postId: post.id,
    eventAt: new Date(post.publishedAt).toISOString(),
    snippet: raw.replace(/\s+/g, " ").trim().slice(0, 360),
    reason: cancellation ? "Офіційно повідомлено про скасування" :
      appliesToKryvyiRih ? "Офіційне повідомлення охоплює Кривий Ріг" :
      "У повідомленні перелічені інші міста/райони; Кривий Ріг не зазначений"
  };
}

async function readJson(kv, key) {
  if (!kv || typeof kv.get !== "function") return null;
  try { const value = await kv.get(key); return value ? JSON.parse(value) : null; }
  catch { return null; }
}
async function writeJson(kv, key, value) {
  if (!kv || typeof kv.put !== "function") return false;
  try { await kv.put(key, JSON.stringify(value)); return true; }
  catch { return false; }
}

function normalizeManual(input) {
  if (!input || typeof input !== "object" || Array.isArray(input)) throw new Error("invalid_manual_settings");
  const mode = ["auto", "active", "inactive"].includes(input.mode) ? input.mode : "auto";
  if (mode === "auto") return null;
  const scope = ["region", "kryvyi_rih", "cities"].includes(input.scope) ? input.scope : "kryvyi_rih";
  const rawHours = Number(input.expiresInHours);
  const expiresInHours = [0, 2, 6, 12, 24, 48, 72].includes(rawHours) ? rawHours : 24;
  const title = typeof input.title === "string" ? input.title.trim().slice(0, 120) : "";
  const message = typeof input.message === "string" ? input.message.trim().slice(0, 600) : "";
  const cities = typeof input.cities === "string" ? input.cities.trim().slice(0, 500) : "";
  const includesKryvyiRih = scope === "region" || scope === "kryvyi_rih" || input.includesKryvyiRih === true;
  let sourceUrl = "";
  if (typeof input.sourceUrl === "string" && input.sourceUrl.trim()) {
    try { const url = new URL(input.sourceUrl.trim()); if (url.protocol !== "https:") throw new Error(); sourceUrl = url.toString().slice(0, 500); }
    catch { throw new Error("invalid_source_url"); }
  }
  const now = Date.now();
  return {
    mode, scope,
    scopeLabel: scope === "region" ? "Уся Дніпропетровська область" :
      scope === "kryvyi_rih" ? "Кривий Ріг / Криворізький район" :
      (cities || "Перелік міст") + (includesKryvyiRih ? " · Кривий Ріг включено" : " · Кривий Ріг не включено"),
    cities, includesKryvyiRih,
    title: title || DEFAULT_TITLE, message: message || DEFAULT_MESSAGE, sourceUrl,
    createdAt: new Date(now).toISOString(),
    expiresAt: expiresInHours ? new Date(now + expiresInHours * 60 * 60 * 1000).toISOString() : null,
    expiresInHours
  };
}

async function refreshAutomaticStatus(env, force = false) {
  const kv = env?.SITE_SETTINGS;
  const previous = await readJson(kv, AUTO_KEY);
  const now = Date.now();
  const checkedAt = Date.parse(previous?.checkedAt || "");
  if (!force && Number.isFinite(checkedAt) && now - checkedAt < CACHE_MS) return previous;
  try {
    const response = await fetch(SOURCE_CHANNEL, {
      headers: {
        "User-Agent": "Mozilla/5.0 (compatible; KryvyiRihAlerts/1.0; +https://kryvyi-rig-alerts.pages.dev)",
        "Accept": "text/html"
      },
      cf: { cacheTtl: 60, cacheEverything: true }
    });
    if (!response.ok) throw new Error("telegram_http_" + response.status);
    const html = await response.text();
    if (html.length > 3000000) throw new Error("telegram_page_too_large");
    const posts = extractTelegramPosts(html);
    const latest = posts.map(post => ({ post, event: classifyEmergencyPost(post) }))
      .filter(item => item.event)
      .sort((a, b) => b.post.publishedAt - a.post.publishedAt)[0];
    let automatic;
    if (latest) {
      const age = now - latest.post.publishedAt;
      if (age > AUTO_MAX_AGE_MS || age < -5 * 60 * 1000) {
        automatic = {
          status: "unknown", appliesToKryvyiRih: false,
          scope: latest.event.scope, scopeLabel: latest.event.scopeLabel,
          source: SOURCE_NAME, sourceUrl: latest.event.sourceUrl, postId: latest.event.postId,
          eventAt: latest.event.eventAt, snippet: latest.event.snippet,
          reason: age > AUTO_MAX_AGE_MS ? "Повідомлення застаріле; потрібне свіже підтвердження" : "Час публікації некоректний"
        };
      } else {
        automatic = { ...latest.event, checkedAt: new Date(now).toISOString(), sourceHealth: "ok" };
      }
    } else if (previous?.eventAt && now - Date.parse(previous.eventAt) <= AUTO_MAX_AGE_MS) {
      automatic = { ...previous, checkedAt: new Date(now).toISOString(), sourceHealth: "ok", reason: "Збережено останнє актуальне офіційне повідомлення" };
    } else {
      automatic = {
        status: "unknown", appliesToKryvyiRih: false, scope: "unknown",
        scopeLabel: "Немає свіжого підтвердженого повідомлення для Кривого Рогу",
        source: SOURCE_NAME, sourceUrl: SOURCE_CHANNEL, postId: null, eventAt: null, snippet: "",
        checkedAt: new Date(now).toISOString(), sourceHealth: "ok",
        reason: "У стрічці не знайдено свіжого повідомлення про екстрені відключення Дніпропетровщини або Кривого Рогу"
      };
    }
    await writeJson(kv, AUTO_KEY, automatic);
    return automatic;
  } catch (error) {
    const previousAge = previous?.eventAt ? now - Date.parse(previous.eventAt) : Infinity;
    const fallback = previous && previousAge <= AUTO_MAX_AGE_MS ? previous : {
      status: "unknown", appliesToKryvyiRih: false, scope: "unknown",
      scopeLabel: "Не вдалося перевірити офіційне джерело",
      source: SOURCE_NAME, sourceUrl: SOURCE_CHANNEL, postId: null, eventAt: null, snippet: "",
      reason: "Джерело тимчасово недоступне; автоматичний статус не підтверджено"
    };
    const result = { ...fallback, checkedAt: new Date(now).toISOString(), sourceHealth: "error", lastError: String(error?.message || error).slice(0, 180) };
    await writeJson(kv, AUTO_KEY, result);
    return result;
  }
}

export async function getEmergencySnapshot(env, options = {}) {
  const automatic = await refreshAutomaticStatus(env, options.forceRefresh === true);
  let manual = await readJson(env?.SITE_SETTINGS, MANUAL_KEY);
  if (manual?.expiresAt && Date.parse(manual.expiresAt) <= Date.now()) {
    manual = null;
    if (env?.SITE_SETTINGS?.delete) { try { await env.SITE_SETTINGS.delete(MANUAL_KEY); } catch {} }
  }
  let active = automatic?.status === "active" && automatic?.appliesToKryvyiRih === true;
  let title = DEFAULT_TITLE, message = DEFAULT_MESSAGE;
  let sourceUrl = automatic?.sourceUrl || SOURCE_CHANNEL;
  let source = automatic?.source || SOURCE_NAME;
  let scopeLabel = automatic?.scopeLabel || "Статус не визначено";
  let mode = "automatic";
  if (manual?.mode === "active") {
    mode = "manual";
    active = manual.scope === "region" || manual.scope === "kryvyi_rih" || manual.includesKryvyiRih === true;
    title = manual.title || DEFAULT_TITLE;
    message = manual.message || DEFAULT_MESSAGE;
    sourceUrl = manual.sourceUrl || "";
    source = "Ручне керування адмінки";
    scopeLabel = manual.scopeLabel || "Ручне повідомлення";
  } else if (manual?.mode === "inactive") {
    mode = "manual"; active = false;
    source = "Ручне вимкнення попередження";
    scopeLabel = "Попередження примусово вимкнено адміністратором";
  }
  return {
    automatic, manual,
    effective: {
      active, title: mode === "automatic" ? DEFAULT_TITLE : title, message,
      sourceUrl, source, scopeLabel, mode,
      updatedAt: mode === "manual" ? manual?.createdAt || null : automatic?.eventAt || null,
      checkedAt: automatic?.checkedAt || null, eventAt: automatic?.eventAt || null
    }
  };
}

export { AUTO_KEY, MANUAL_KEY, SOURCE_CHANNEL, SOURCE_NAME, normalizeManual };
