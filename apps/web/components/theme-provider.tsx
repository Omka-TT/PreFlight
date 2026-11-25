"use client";

import { ThemeProvider as NextThemesProvider } from "next-themes";
import type { ReactNode } from "react";

/**
 * Тема одна — светлая (решение владельца 25.11.2026); сохранённый раньше выбор «тёмная» не
 * действует. next-themes оставлен, чтобы вернуть тёмную тему без новой зависимости.
 */
export function ThemeProvider({ children }: { children: ReactNode }) {
  return (
    <NextThemesProvider
      attribute="class"
      forcedTheme="light"
      enableSystem={false}
      disableTransitionOnChange
    >
      {children}
    </NextThemesProvider>
  );
}
