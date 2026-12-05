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
    // Первый тест в файле с экраном импортирует всё дерево компонентов; при параллельном
    // прогоне 25 файлов это дольше 5 с по умолчанию (05.12.2026: 4 таймаута и без правок).
    testTimeout: 20_000,
  },
});
