/**
 * Adaptive scheduler for Kryvyi Rih Alerts.
 *
 * Cloudflare wakes this Worker every minute. It dispatches a real GitHub
 * schedule check every 3 minutes, 24/7. Europe/Kyiv is retained for
 * accurate local-time logging across DST changes.
 *
 * Stores the GitHub fine-grained token as the Worker secret GITHUB_TOKEN.
 */
const OWNER = "korol5855";
const REPO = "kryvyi-rig-alerts";
import { getKyivSchedule, shouldDispatchScheduleCheck, TIME_ZONE } from "./schedule.mjs";

const OWNER = "korol5855";
const REPO = "kryvyi-rig-alerts";
const EVENT_TYPE = "schedule-check";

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
    if (!shouldDispatchScheduleCheck({ hour, minute })) {
      console.log(`Skipped schedule refresh at ${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")} Kyiv; cadence is every ${intervalMinutes} minutes.`);
      return;
    }

    await dispatchScheduleCheck(env.GITHUB_TOKEN, controller.scheduledTime);
    console.log(`Dispatched ${EVENT_TYPE} at ${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")} Kyiv (every ${intervalMinutes} minutes, ${TIME_ZONE}).`);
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
      dispatch_schedule_kyiv: "every 5 minutes from 01:00 to 18:59 and every 3 minutes from 19:00 to 00:59 (Europe/Kyiv)",
    });
  },
};
