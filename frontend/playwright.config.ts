import path from "node:path";
import { defineConfig, devices } from "@playwright/test";

const API = 8100;
const WEB = 5174;

// End-to-end tests: a real API on a temporary database + the Vite dev server + a real Chromium.
export default defineConfig({
  testDir: "./e2e",
  testMatch: "**/*.spec.ts",
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  timeout: 45_000,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: { baseURL: `http://localhost:${WEB}`, trace: "retain-on-failure", ...devices["Desktop Chrome"] },
  webServer: [
    {
      command: "node e2e/start-backend.mjs",
      url: `http://localhost:${API}/health`,
      timeout: 180_000,
      reuseExistingServer: false,
    },
    {
      command: `npx vite --port ${WEB} --strictPort`,
      url: `http://localhost:${WEB}`,
      timeout: 60_000,
      reuseExistingServer: false,
      env: {
        VITE_API_URL: `http://localhost:${API}`,
        VITE_DEMO_PASSWORD_HR: "",
        VITE_DEMO_PASSWORD_MANAGER: "",
        VITE_DEMO_PASSWORD_EMPLOYEE: "",
        VITE_DEMO_PASSWORD_CEO: "",
      },
    },
  ],
  outputDir: path.join("test-results"),
});
