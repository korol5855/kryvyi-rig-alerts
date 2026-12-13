/**
 * Adaptive scheduler for Kryvyi Rih Alerts.
 *
 * Cloudflare wakes this Worker every minute. It dispatches a real GitHub
 * schedule check every 5 minutes from 01:00 to 18:59 Kyiv time, and every
 * 3 minutes from 19:00 to 00:59 Kyiv time. Europe/Kyiv handles DST changes.
 *
 * Stores the GitHub fine-grained token as the Worker secret GITHUB_TOKEN.
 */
const OWNER = "korol5855";
const REPO = "kryvyi-rig-alerts";
const EVENT_TYPE = "schedule-check";
const TIME_ZONE = "Europe/Kyiv";

function getKyivSchedule(scheduledTime) {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: TIME_ZONE,
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(new Date(scheduledTime));

  const hour = Number(parts.find((part) => part.type === "hour")?.value);
  const minute = Number(parts.find((part) => part.type === "minute")?.value);
  const intervalMinutes = hour >= 19 || hour < 1 ? 3 : 5;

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

export default {
  async scheduled(controller, env) {
    if (!env.GITHUB_TOKEN) {
      throw new Error("Missing Worker secret GITHUB_TOKEN");
    }

    const { hour, minute, intervalMinutes } = getKyivSchedule(controller.scheduledTime);
    if (minute % intervalMinutes !== 0) {
      console.log(`Skipped dispatch at ${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")} Kyiv; next cadence is every ${intervalMinutes} minutes.`);
      return;
    }

    await dispatchScheduleCheck(env.GITHUB_TOKEN, controller.scheduledTime);
    console.log(`Dispatched ${EVENT_TYPE} at ${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")} Kyiv (every ${intervalMinutes} minutes).`);
  },

  // Read-only health endpoint for a manual deployment check.
  async fetch(request, env) {
    if (request.method !== "GET") {
      return new Response("Method not allowed", { status: 405 });
    }
    return Response.json({
      service: "kryvyi-rig-alerts-scheduler",
      configured: Boolean(env.GITHUB_TOKEN),
      cron: "* * * * *",
      dispatch_schedule_kyiv: {
        "01:00-18:59": "every 5 minutes",
        "19:00-00:59": "every 3 minutes",
      },
    });
  },
};
