const REPO = "korol5855/kr-alerts-android";
const API = "https://api.github.com/repos/" + REPO;

export async function onRequestGet({ env }) {
  const token = typeof env.GITHUB_API_TOKEN === "string" ? env.GITHUB_API_TOKEN.trim() : "";
  if (!token) return new Response("Update service is not configured", { status: 503 });
  try {
    const headers = {
      Accept: "application/vnd.github+json",
      Authorization: "Bearer " + token,
      "User-Agent": "KR-Alerts-Update-Service",
      "X-GitHub-Api-Version": "2022-11-28"
    };
    const releaseResponse = await fetch(API + "/releases/latest", { headers });
    if (!releaseResponse.ok) return new Response("Cannot read latest release", { status: 502 });
    const release = await releaseResponse.json();
    const asset = Array.isArray(release.assets)
      ? release.assets.find(item => typeof item.name === "string" && item.name.endsWith(".apk"))
      : null;
    if (!asset) return new Response("APK asset not found", { status: 404 });

    const downloadResponse = await fetch(API + "/releases/assets/" + asset.id, {
      headers: { ...headers, Accept: "application/octet-stream" }
    });
    if (!downloadResponse.ok || !downloadResponse.body) {
      return new Response("APK download failed: HTTP " + downloadResponse.status, { status: 502 });
    }
    return new Response(downloadResponse.body, {
      headers: {
        "Content-Type": "application/vnd.android.package-archive",
        "Content-Disposition": 'attachment; filename="kr-alerts-update.apk"',
        "Cache-Control": "no-store"
      }
    });
  } catch (error) {
    return new Response(error instanceof Error ? error.message : "Update download failed", { status: 502 });
  }
}
