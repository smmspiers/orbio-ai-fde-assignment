/// <reference types="vitest/config" />
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    // The FastAPI app serves everything under /api (see api/src/sazon/main.py). SAZON_API_URL
    // points the dev server at another one, e.g. a second API on a demo database.
    proxy: { "/api": process.env.SAZON_API_URL ?? "http://localhost:8000" },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    env: { TZ: "UTC" }, // the chat guesses the country from the time zone: not from the developer's
  },
});
