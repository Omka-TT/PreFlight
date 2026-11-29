"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MotionConfig } from "framer-motion";
import { useState, type ReactNode } from "react";

import { ThemeProvider } from "@/components/theme-provider";

/** Общие провайдеры приложения: движение, тема и кеш серверных данных (TanStack Query). */
export function Providers({ children }: { children: ReactNode }) {
  // Клиент создаётся один раз на вкладку и не пересоздаётся при перерисовках.
  const [queryClient] = useState(() => new QueryClient());

  return (
    <QueryClientProvider client={queryClient}>
      {/* «Меньше движения» в системе выключает анимации framer-motion. */}
      <MotionConfig reducedMotion="user">
        <ThemeProvider>{children}</ThemeProvider>
      </MotionConfig>
    </QueryClientProvider>
  );
}
