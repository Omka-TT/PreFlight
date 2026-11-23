import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

export default defineConfig({
  resolve: {
    alias: {
      "@": fileURLToPath(new URL(".", import.meta.url)),
    },
  },
  test: {
    environment: "node",
    // .tsx — тесты, которые рендерят экраны (tests/screens.test.tsx).
    include: ["tests/**/*.test.ts", "tests/**/*.test.tsx"],
  },
});
