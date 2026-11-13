"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";

import { ThemeProvider } from "@/components/theme-provider";

/** Общие провайдеры приложения: тема и кеш серверных данных (TanStack Query). */
export function Providers({ children }: { children: ReactNode }) {
  // Клиент создаётся один раз на вкладку и не пересоздаётся при перерисовках.
  const [queryClient] = useState(() => new QueryClient());

  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider>{children}</ThemeProvider>
    </QueryClientProvider>
  );
}
