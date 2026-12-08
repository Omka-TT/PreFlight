"use client";

import { ThemeProvider as NextThemesProvider } from "next-themes";
import type { ReactNode } from "react";

/**
 * Тема одна — тёмная (решение владельца 29.11.2026): переключателя нет, сохранённый раньше
 * выбор «светлая» не действует. Светлые токены в globals.css оставлены, чтобы вернуть тему
 * без перерисовки компонентов.
 */
export function ThemeProvider({ children }: { children: ReactNode }) {
  return (
    <NextThemesProvider attribute="class" forcedTheme="dark" enableSystem={false}>
      {children}
    </NextThemesProvider>
  );
}
