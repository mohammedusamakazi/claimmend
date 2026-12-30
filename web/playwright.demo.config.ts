import { defineConfig } from "@playwright/test";

// The narrated demo (demo/README.md). The page is laid out at 1280x720 and drawn at 1.5x, and
// Chromium streams it frame by frame at 1920x1080 (web/demo/demo.spec.ts).
export default defineConfig({
  testDir: "demo",
  timeout: 40 * 60_000,
  expect: { timeout: 90_000 },
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: process.env.CLAIMMEND_APP_URL ?? "http://localhost:8000",
    viewport: { width: 1280, height: 720 },
    deviceScaleFactor: 1.5,
    actionTimeout: 90_000,
  },
});
