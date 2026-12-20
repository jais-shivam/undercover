import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "e2e",
  workers: 1,
  outputDir: "e2e/test-results",
  reporter: "list",
  use: { baseURL: "http://127.0.0.1:5174" },
  webServer: [
    {
      command: "uv run -m e2e.servers receiver",
      url: "http://127.0.0.1:8003/notifications",
      env: { UNDERCOVER_API_KEY: "e2e" },
    },
    {
      command: "uv run -m e2e.servers auth",
      url: "http://127.0.0.1:8004/auth/v1/.well-known/jwks.json",
    },
    {
      command: "uv run -m e2e.servers judge",
      url: "http://127.0.0.1:8005/health",
    },
    {
      command: "uv run -m e2e.servers backend",
      url: "http://127.0.0.1:8010/api/health",
      env: {
        OPENROUTER_API_KEY: "e2e",
        OPENROUTER_DECISIONS_URL: "http://127.0.0.1:8005",
        UNDERCOVER_API_KEY: "e2e",
      },
    },
    {
      command:
        "npx vite dashboard --mode test --host 127.0.0.1 --port 5174 --strictPort",
      url: "http://127.0.0.1:5174",
      env: {
        UNDERCOVER_BACKEND: "http://127.0.0.1:8010",
        VITE_SUPABASE_URL: "http://127.0.0.1:8004",
        VITE_SUPABASE_PUBLISHABLE_KEY: "sb_publishable_e2e",
      },
    },
  ],
});
