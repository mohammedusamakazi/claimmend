import { defineConfig } from "@playwright/test";

// The narrated demo (demo/README.md). A visible Chromium in kiosk mode on a virtual display, which
// ffmpeg records; the page is laid out at 1280x720 and drawn at 1920x1080 for sharp text.
export default defineConfig({
  testDir: "demo",
  timeout: 40 * 60_000,
  expect: { timeout: 90_000 },
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: process.env.CLAIMMEND_APP_URL ?? "http://localhost:8000",
    headless: false,
    actionTimeout: 90_000,
    viewport: null,
    launchOptions: {
      args: [
        "--kiosk",
        "--window-position=0,0",
        "--window-size=1920,1080",
        "--force-device-scale-factor=1.5",
        "--disable-infobars",
        "--no-first-run",
      ],
    },
  },
});
