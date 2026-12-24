import { defineConfig } from "@playwright/test";
export default defineConfig({ testDir: ".", timeout: 120000, expect: { timeout: 15000 }, outputDir: "/tmp/results", workers: 1, use: { baseURL: process.env.BASE, viewport: { width: 1440, height: 900 }, launchOptions: { args: ["--host-resolver-rules=MAP localhost:8096 proxy:8080"] }, trace: "off", actionTimeout: 15000 } });
