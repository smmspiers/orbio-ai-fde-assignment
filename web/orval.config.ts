import { defineConfig } from "orval";

// Generates typed fetch functions + TanStack Query hooks from the API's OpenAPI schema.
// Run from the repo root with `pnpm gen:api-types` (exports the schema, then runs this).
export default defineConfig({
  api: {
    input: "./openapi.json",
    output: {
      target: "./src/api/generated.ts",
      client: "react-query",
      httpClient: "fetch",
      clean: true,
    },
  },
});
