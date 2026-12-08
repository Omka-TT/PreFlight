"use client";

import { createContext, type ReactNode } from "react";

/** Язык запроса для серверной отрисовки клиентских компонентов (lib/i18n.ts). */
export const LocaleContext = createContext<string>("ru");

export function LocaleProvider({ locale, children }: { locale: string; children: ReactNode }) {
  return <LocaleContext value={locale}>{children}</LocaleContext>;
}
