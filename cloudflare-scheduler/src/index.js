/**
 * Adaptive scheduler for Kryvyi Rih Alerts.
 *
 * Cloudflare wakes this Worker every minute so it can enforce the local
 * cadence: every minute, 24/7, using the Cloudflare one-minute cron trigger.
 *
 * Stores the GitHub fine-grained token as the Worker secret GITHUB_TOKEN.
 */
const OWNER = "korol5855";
const REPO = "kryvyi-rig-alerts";
const EVENT_TYPE = "schedule-check";
const TIME_ZONE = "Europe/Kyiv";
const DTEK_BASE_URL = "https://www.dtek-dnem.com.ua";
const DTEK_AJAX_URL = `${DTEK_BASE_URL}/ua/ajax`;
const DTEK_SCHEDULE_URL = `${DTEK_BASE_URL}/ua/shutdowns`;
const DTEK_USER_AGENT =
  "KR-Alerts/1.0 (+https://github.com/korol5855/kryvyi-rig-alerts)";

function getKyivSchedule(scheduledTime) {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: TIME_ZONE,
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(new Date(scheduledTime));

  const hour = Number(parts.find((part) => part.type === "hour")?.value);
  const minute = Number(parts.find((part) => part.type === "minute")?.value);
  const intervalMinutes = 1;

  return { hour, minute, intervalMinutes };
}

async function dispatchScheduleCheck(token, scheduledTime) {
  const response = await fetch(`https://api.github.com/repos/${OWNER}/${REPO}/dispatches`, {
    method: "POST",
    headers: {
      "Accept": "application/vnd.github+json",
      "Authorization": `Bearer ${token}`,
      "X-GitHub-Api-Version": "2022-11-28",
      "Content-Type": "application/json",
      "User-Agent": "KryvyiRigAlerts-Cloudflare-Scheduler",
    },
    body: JSON.stringify({
      event_type: EVENT_TYPE,
      client_payload: { scheduled_at: new Date(scheduledTime).toISOString() },
    }),
  });

  if (response.status !== 204) {
    const detail = await response.text();
    throw new Error(`GitHub repository_dispatch failed (${response.status}): ${detail.slice(0, 500)}`);
  }
}

function responseMarkers(body) {
  const normalized = String(body || "").toLowerCase();
  const checks = {
    imperva: ["incapsula", "_incapsula_resource", "visid_incap"],
    cloudflare: ["cf-chl-", "challenge-platform", "attention required! | cloudflare"],
    captcha: ["captcha", "verify you are human", "robot check"],
    access_denied: ["access denied", "request rejected", "forbidden"],
  };
  return Object.entries(checks)
    .filter(([, values]) => values.some((value) => normalized.includes(value)))
    .map(([name]) => name);
}

function cookieNames(response) {
  const raw = response.headers.get("set-cookie") || "";
  return [...raw.matchAll(/(?:^|,\s*)([^=;,\s]+)=/g)]
    .map((match) => match[1])
    .filter((name) => name.startsWith("_csrf"));
}

async function inspectDtekEndpoint(url, options, kind) {
  try {
    const response = await fetch(url, options);
    const body = await response.text();
    const csrfCookies = kind === "ajax" ? cookieNames(response) : [];
    const markers = responseMarkers(body.slice(0, 250_000));
    const accessible = kind === "ajax"
      ? response.ok || (response.status === 400 && csrfCookies.length > 0 && markers.length === 0)
      : response.ok && markers.length === 0;

    return {
      status: response.status,
      accessible,
      content_type: response.headers.get("content-type") || null,
      server: response.headers.get("server") || null,
      x_iinfo: response.headers.get("x-iinfo") || null,
      cf_ray: response.headers.get("cf-ray") || null,
      body_bytes: new TextEncoder().encode(body).length,
      body_markers: markers,
      csrf_cookie_names: csrfCookies,
    };
  } catch (error) {
    return {
      accessible: false,
      error: error instanceof Error ? error.message : String(error),
    };
  }
}

async function dtekDiagnostic(request) {
  // Cache only the small diagnostic result, not cookies or any session material.
  // This keeps public probing bounded to roughly one check per minute per edge POP.
  const cache = caches.default;
  const cacheKey = new Request(new URL("/__dtek-diagnostic-cache", request.url));
  const cached = await cache.match(cacheKey);
  if (cached) return cached;

  const commonHeaders = {
    "User-Agent": DTEK_USER_AGENT,
    "Accept-Language": "uk-UA,uk;q=0.9,en;q=0.8",
  };

  const page = await inspectDtekEndpoint(
    DTEK_SCHEDULE_URL,
    {
      method: "GET",
      headers: {
        ...commonHeaders,
        "Accept": "text/html,application/xhtml+xml",
      },
      redirect: "follow",
    },
    "page",
  );

  const ajax = await inspectDtekEndpoint(
    DTEK_AJAX_URL,
    {
      method: "POST",
      headers: {
        ...commonHeaders,
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "Origin": DTEK_BASE_URL,
        "Referer": DTEK_SCHEDULE_URL,
        "X-Requested-With": "XMLHttpRequest",
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
      },
      body: "method=getHomeNum",
      redirect: "follow",
    },
    "ajax",
  );

  const result = {
    service: "kryvyi-rig-alerts-scheduler",
    build: "dtek-diagnostic-2026-12-31",
    request_path: new URL(request.url).pathname,
    probe: "direct-dtek-origin",
    checked_at: new Date().toISOString(),
    cloudflare_edge: request.cf?.colo || null,
    page,
    ajax,
    direct_access_available: Boolean(page.accessible || ajax.accessible),
  };

  const response = Response.json(result, {
    headers: {
      "Cache-Control": "public, max-age=55",
      "X-KR-Worker-Build": "dtek-diagnostic-2026-12-31",
    },
  });
  await cache.put(cacheKey, response.clone());
  return response;
}

export default {
  async scheduled(controller, env) {
    if (!env.GITHUB_TOKEN) {
      throw new Error("Missing Worker secret GITHUB_TOKEN");
    }

    const { hour, minute, intervalMinutes } = getKyivSchedule(controller.scheduledTime);
    if (minute % intervalMinutes !== 0) {
      console.log(`Skipped dispatch at ${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")} Kyiv; next check is every ${intervalMinutes} minutes.`);
      return;
    }

    await dispatchScheduleCheck(env.GITHUB_TOKEN, controller.scheduledTime);
    console.log(`Dispatched ${EVENT_TYPE} at ${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")} Kyiv (every ${intervalMinutes} minutes).`);
  },

  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method !== "GET") {
      return new Response("Method not allowed", { status: 405 });
    }

    const normalizedPath = url.pathname.endsWith("/") && url.pathname !== "/" ? url.pathname.slice(0, -1) : url.pathname;
    if (normalizedPath === "/dtek-diagnostic" || (normalizedPath === "/" && url.searchParams.get("probe") === "dtek")) {
      return dtekDiagnostic(request);
    }

    if (url.pathname !== "/") {
      return new Response("Not found", { status: 404 });
    }

    return Response.json({
      service: "kryvyi-rig-alerts-scheduler",
      configured: Boolean(env.GITHUB_TOKEN),
      cron: "* * * * *",
      dispatch_schedule_kyiv: "every minute, 24/7",
      build: "dtek-diagnostic-2026-12-31",
      request_path: url.pathname,
    });
  },
};
