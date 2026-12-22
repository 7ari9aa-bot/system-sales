import { defineConfig, devices } from "@playwright/test";

const baseURL = process.env.BASE_URL || "http://127.0.0.1:4173";
const runAgainstLocalBuild = !process.env.BASE_URL;

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  // Workers stay at Playwright's default (half the cores): forcing 4 on
  // the 4-vCPU CI runner made the suite slower, not faster — 19.1 min
  // and 11 timeout failures vs ~13.4 min green (PR #445 first run).
  forbidOnly: Boolean(process.env.CI),
  // Two retries on CI: the live-api suite runs fully parallel against one
  // uvicorn on a small runner, and the API log dump proved the failures are
  // UI-timing races (every request 200, elements slower than the 5s default)
  // — not app breakage. A second attempt absorbs the runner-load spikes.
  retries: process.env.CI ? 2 : 0,
  // Assertions wait as long as a slow runner needs; 5s (the default) is what made the
  // live-api and Facebook suites flap. This belongs at the top level, not inside `use`.
  expect: { timeout: 10_000 },
  // The github reporter turns failures into check annotations naming the
  // spec; without it a red e2e job says only "exit code 1" to anyone
  // reading the API, and the log is the only place the name exists.
  reporter: process.env.CI ? [["list"], ["github"]] : "list",
  use: {
    baseURL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    actionTimeout: 10_000,
    navigationTimeout: 15_000,
  },
  // The deep crawl registers a real tenant through the UI — it needs the
  // live API (the backend job sets E2E_LIVE_API=1); without a backend the
  // vite proxy errors would fail the whole suite.
  testIgnore: process.env.E2E_LIVE_API ? [] : ["**/deep-crawl.spec.js"],
  // A fake microphone, so the voice-note flow runs a real MediaRecorder in CI.
  projects: [{
    name: "chromium",
    use: {
      ...devices["Desktop Chrome"],
      launchOptions: { args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"] },
    },
  }],
  webServer: runAgainstLocalBuild
    ? {
        command: "npm run preview -- --host 127.0.0.1",
        url: baseURL,
        reuseExistingServer: !process.env.CI,
        timeout: 30_000,
      }
    : undefined,
});
