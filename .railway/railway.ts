import { defineRailway, github, project, service, volume } from "railway/iac";

// This partial owns only the DTEK API and its data volume; it cannot remove
// unrelated resources from an existing Railway environment.
export const partial = "kr-alerts-dtek-api";

export default defineRailway(() => {
  // Keep the API and its persistent volume in the same European region.
  const data = volume("dtek-data", {
    region: "europe-west4",
    sizeMB: 1024,
  });

  const api = service("dtek-data-api", {
    source: github("korol5855/kryvyi-rig-alerts", { branch: "main" }),
    build: {
      builder: "DOCKERFILE",
      dockerfilePath: "deploy/power-outage-api/Dockerfile",
      watchPatterns: [
        "deploy/power-outage-api/**",
        ".railway/railway.ts",
        "package.json",
      ],
    },
    healthcheck: "/health",
    healthcheckTimeout: 120,
    replicas: { "europe-west4": 1 },
    volumeMounts: {
      "/data": { ...data, backupSchedules: ["DAILY"] },
    },
  });

  return project("KR Alerts DTEK API", {
    resources: [api, data],
  });
});
