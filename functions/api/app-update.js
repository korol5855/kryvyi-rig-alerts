const REPO = "korol5855/kr-alerts-android";
const API = "https://api.github.com/repos/" + REPO;

async function latestRelease(env) {
  const token = typeof env.GITHUB_API_TOKEN === "string" ? env.GITHUB_API_TOKEN.trim() : "";
  if (!token) throw new Error("GITHUB_API_TOKEN is not configured");
  const response = await fetch(API + "/releases/latest", {
    headers: {
      Accept: "application/vnd.github+json",
      Authorization: "Bearer " + token,
      "User-Agent": "KR-Alerts-Update-Service",
      "X-GitHub-Api-Version": "2022-11-28"
    }
  });
  if (!response.ok) throw new Error("GitHub release lookup failed: HTTP " + response.status);
  return response.json();
}

export async function onRequestGet({ env }) {
  try {
    const release = await latestRelease(env);
    const apk = Array.isArray(release.assets)
      ? release.assets.find(asset => typeof asset.name === "string" && asset.name.endsWith(".apk"))
      : null;
    if (!apk) return Response.json({ error: "APK asset not found" }, { status: 404 });
    return Response.json({
      tag_name: release.tag_name,
      assets: [{ name: apk.name, browser_download_url: "https://kryvyi-rig-alerts.pages.dev/api/app-update/apk" }]
    }, {
      headers: { "Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache" }
    });
  } catch (error) {
    return Response.json({ error: error instanceof Error ? error.message : "Update lookup failed" }, {
      status: 502,
      headers: { "Cache-Control": "no-store" }
    });
  }
}
