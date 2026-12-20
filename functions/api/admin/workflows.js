import { isAdminRequest } from "../../_auth.js";

const REPOSITORY = "korol5855/kryvyi-rig-alerts";
const WORKFLOWS = [
  { id: "update-schedule.yml", title: "Автоматичне оновлення графіка" },
  { id: "power-reminders.yml", title: "Telegram · нагадування" }
];

export async function onRequestGet({ request, env }) {
  if (!(await isAdminRequest(request, env))) {
    return Response.json({ error: "unauthorized" }, {
      status: 401,
      headers: { "Cache-Control": "no-store" }
    });
  }

  const headers = {
    Accept: "application/vnd.github+json",
    "User-Agent": "Kryvyi-Rih-Alerts-Admin",
    "X-GitHub-Api-Version": "2022-11-28"
  };
  if (env.GITHUB_API_TOKEN) {
    headers.Authorization = "Bearer " + env.GITHUB_API_TOKEN;
  }

  const results = await Promise.all(WORKFLOWS.map(async (workflow) => {
    try {
      const url = "https://api.github.com/repos/" + REPOSITORY +
        "/actions/workflows/" + workflow.id + "/runs?per_page=1";
      const response = await fetch(url, { headers });
      if (!response.ok) {
        return { id: workflow.id, title: workflow.title, ok: false, error: "GitHub HTTP " + response.status };
      }
      const data = await response.json();
      const run = Array.isArray(data.workflow_runs) ? data.workflow_runs[0] : null;
      if (!run) {
        return { id: workflow.id, title: workflow.title, ok: true, status: "none" };
      }
      return {
        id: workflow.id,
        title: workflow.title,
        ok: true,
        status: run.status || "unknown",
        conclusion: run.conclusion || null,
        created_at: run.created_at || null,
        updated_at: run.updated_at || null,
        html_url: run.html_url || null,
        display_title: run.display_title || null
      };
    } catch {
      return { id: workflow.id, title: workflow.title, ok: false, error: "Не вдалося отримати статус запуску" };
    }
  }));

  return Response.json({ workflows: results, checked_at: new Date().toISOString() }, {
    headers: { "Cache-Control": "no-store", "Pragma": "no-cache" }
  });
}
