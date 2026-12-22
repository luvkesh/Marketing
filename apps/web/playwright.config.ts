import { defineConfig, devices } from "@playwright/test";


/**
 * End-to-end tests against the real API, Postgres and Redis (P1 exit criterion 1:
 * two organizations onboarded through the UI). Before running, migrate the database
 * and create the app and platform roles (`make migrate`), and build the web app (`pnpm build`). Object
 * storage is moto's S3 server on :9000 (or MinIO from `make up`, reused when running).
 */
const env = {
  MOS_ENVIRONMENT: process.env.MOS_ENVIRONMENT ?? "local",
  MOS_AUTH_DEV_SECRET: process.env.MOS_AUTH_DEV_SECRET ?? "e2e-dev-secret-0123456789abcdef-0123",
  MOS_SESSION_SECRET: process.env.MOS_SESSION_SECRET ?? "e2e-session-secret-0123456789abcdef",
  MOS_API_URL: "http://localhost:8000",
  MOS_WEB_URL: "http://localhost:3000",
  // Object storage: moto's S3 server stands in for S3/MinIO; browsers upload to it directly.
  MOS_S3_ENDPOINT_URL: "http://localhost:9000",
  MOS_UPLOAD_ORIGIN: "http://localhost:9000",
  // A Google OAuth client that exists only here: tests answer Google's pages themselves
  // and never reach Google (e2e/platform-sign-in.spec.ts).
  MOS_GOOGLE_OAUTH_CLIENT_ID: "e2e-client.apps.googleusercontent.com",
  MOS_GOOGLE_OAUTH_CLIENT_SECRET: "e2e-placeholder",
  // The platform operator of e2e/platform-admin.spec.ts (a dev sign-in's subject).
  MOS_PLATFORM_ADMIN_SUBJECTS: '["dev:operator@platform.test"]',
  // Company sign-in (single sign-on): this domain's company signs in through its own
  // identity provider; the dev sign-in stands in for it (e2e/sign-in.spec.ts).
  MOS_COMPANY_SIGN_IN_PROVIDER: "local",
  MOS_COMPANY_SIGN_IN_LOCAL_DOMAINS: '["sso.example.test"]',
  // Sign in with Google, Apple and Microsoft buttons (locally they lead to the dev sign-in).
  MOS_SIGN_IN_PROVIDERS: "google,apple,microsoft",
  // Free stock libraries answer from the API's own stand-in (mos.creative.stock_twin).
  MOS_STOCK_TWIN: "true",
  // The own sign-in screens' WorkOS API: a twin on :8020 (mos.iam.workos_twin, every code is
  // 123456). The API accepts its session tokens; the second web server on :3001 shows the
  // own screens (e2e/own-sign-in.spec.ts).
  MOS_AUTH_SESSION_CLIENT_ID: "client_E2E",
  MOS_WORKOS_CLIENT_ID: "client_E2E",
  MOS_WORKOS_API_KEY: "sk_test_e2e",
  MOS_WORKOS_API_URL: "http://localhost:8020",
  // The twin's two-step sign-in is Required, as WorkOS MFA Required: its sessions count as
  // two-step sign-ins for "Confirm it's you" (the dev sign-in's tokens still show theirs).
  MOS_AUTH_SESSION_REQUIRES_MFA: "true",
};
/** The same web app with the own sign-in screens switched on. */
const ownEnv = { ...env, MOS_SIGN_IN_MODE: "own", MOS_WEB_URL: "http://localhost:3001" };
/**
 * The app's own second step (text or WhatsApp codes, MOS_SECOND_STEP=own): a second API on
 * :8001 and web app on :3002, with a WorkOS twin on :8021 whose two-step sign-in is Optional.
 * Codes sent are written to a file the spec reads (e2e/own-second-step.spec.ts, same path).
 */
const CODE_FILE = "/tmp/mos-e2e-second-step-codes.txt";
const secondStepApiEnv = {
  ...env,
  MOS_SECOND_STEP: "own",
  MOS_SECOND_STEP_SMS: "local",
  MOS_SECOND_STEP_WHATSAPP: "local",
  MOS_SECOND_STEP_LOCAL_CODE_FILE: CODE_FILE,
  MOS_WORKOS_API_URL: "http://localhost:8021",
  MOS_WEB_URL: "http://localhost:3002",
};
const secondStepWebEnv = {
  ...ownEnv,
  MOS_SECOND_STEP: "own",
  MOS_API_URL: "http://localhost:8001",
  MOS_WORKOS_API_URL: "http://localhost:8021",
  MOS_WEB_URL: "http://localhost:3002",
};

export default defineConfig({
  testDir: "e2e",
  fullyParallel: false,
  retries: 0,
  // Pages render on the server from several API reads. On a shared CI runner (two browsers,
  // the web server, the API, Postgres, Redis and moto) the first check after a navigation
  // sometimes needed more than Playwright's 5 s default, and a long spec more than 30 s in
  // all, so one spec failed at random on pages no change touched. A missing element still
  // fails, only later. Specs that need more set their own timeout.
  expect: { timeout: 15_000 },
  timeout: 60_000,
  reporter: process.env.CI ? "github" : "list",
  use: { baseURL: "http://localhost:3000", trace: "off", screenshot: "only-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: "uv run moto_server -H 127.0.0.1 -p 9000",
      cwd: "../api",
      url: "http://localhost:9000/",
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
    },
    {
      command: "uv run python -m mos.cli storage-bootstrap && uv run uvicorn mos.main:app --port 8000",
      cwd: "../api",
      url: "http://localhost:8000/healthz",
      env: { ...process.env, ...env } as Record<string, string>,
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
    },
    {
      command: "uv run uvicorn mos.iam.workos_twin:app --port 8020",
      cwd: "../api",
      url: "http://localhost:8020/sso/jwks/client_E2E",
      env: { ...process.env, ...env } as Record<string, string>,
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
    },
    {
      command: "uv run uvicorn mos.iam.workos_twin:app --port 8021",
      cwd: "../api",
      url: "http://localhost:8021/sso/jwks/client_E2E",
      env: { ...process.env, ...env, MOS_WORKOS_API_URL: "http://localhost:8021", MOS_TWIN_MFA: "optional" } as Record<string, string>,
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
    },
    {
      command: "uv run uvicorn mos.main:app --port 8001",
      cwd: "../api",
      url: "http://localhost:8001/healthz",
      env: { ...process.env, ...secondStepApiEnv } as Record<string, string>,
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
    },
    {
      command: "pnpm start -p 3002",
      url: "http://localhost:3002",
      env: { ...process.env, ...secondStepWebEnv } as Record<string, string>,
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
    },
    {
      command: "pnpm start -p 3001",
      url: "http://localhost:3001",
      env: { ...process.env, ...ownEnv } as Record<string, string>,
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
