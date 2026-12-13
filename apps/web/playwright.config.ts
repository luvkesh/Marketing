import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests against the real API, Postgres and Redis (P1 exit criterion 1:
 * two organizations onboarded through the UI). Before running, migrate the database
 * and create the app role (`make migrate`), and build the web app (`pnpm build`).
 */
const env = {
  MOS_ENVIRONMENT: process.env.MOS_ENVIRONMENT ?? "local",
  MOS_AUTH_DEV_SECRET: process.env.MOS_AUTH_DEV_SECRET ?? "e2e-dev-secret-0123456789abcdef-0123",
  MOS_SESSION_SECRET: process.env.MOS_SESSION_SECRET ?? "e2e-session-secret-0123456789abcdef",
  MOS_API_URL: "http://localhost:8000",
  MOS_WEB_URL: "http://localhost:3000",
};

export default defineConfig({
  testDir: "e2e",
  fullyParallel: false,
  retries: 0,
  reporter: process.env.CI ? "github" : "list",
  use: { baseURL: "http://localhost:3000", trace: "off" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: "uv run uvicorn mos.main:app --port 8000",
      cwd: "../api",
      url: "http://localhost:8000/healthz",
      env: { ...process.env, ...env } as Record<string, string>,
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
    },
    {
      command: "pnpm start -p 3000",
      url: "http://localhost:3000",
      env: { ...process.env, ...env } as Record<string, string>,
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
    },
  ],
});
