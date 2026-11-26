"use client";

import { ThemeProvider as NextThemesProvider } from "next-themes";
import type { ReactNode } from "react";

/**
 * Светлая по умолчанию, тёмная — переключателем в верхней панели (решение владельца
 * 26.11.2026). Выбор хранится в браузере; next-themes ставит класс до первой отрисовки,
 * поэтому страница не мигает.
 */
export function ThemeProvider({ children }: { children: ReactNode }) {
  return (
    <NextThemesProvider
      attribute="class"
      defaultTheme="light"
      enableSystem={false}
      disableTransitionOnChange
    >
      {children}
    </NextThemesProvider>
  );
}
