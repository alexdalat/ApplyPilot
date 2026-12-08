import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

const root = (relative: string) =>
  fileURLToPath(new URL(relative, import.meta.url));

export default defineConfig({
  resolve: {
    alias: {
      "@": root("."),
      // Next resolves `server-only` itself; under vitest it is an empty module.
      "server-only": root("test/server-only.ts"),
    },
  },
});
