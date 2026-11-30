"use client";

import { Globe } from "lucide-react";
import { useState } from "react";

import { updateLocale } from "@/lib/api-client";
import { LOCALE_COOKIE, LOCALES, currentLocale, getMessages, type Locale } from "@/lib/i18n";
import { getBrowserAccessToken } from "@/lib/supabase/token";
import { cn } from "@/lib/utils";

/** Названия языков — на самих языках: человек находит свой, даже не понимая текущий. */
export const LOCALE_NAMES: Record<Locale, string> = {
  ky: "Кыргызча",
  ru: "Русский",
  en: "English",
};
const YEAR_SEC = 60 * 60 * 24 * 365;

/** Запоминает язык в cookie (и в профиле, если вошёл) и перезагружает страницу. */
export async function chooseLocale(locale: Locale, persist: boolean): Promise<void> {
  document.cookie = `${LOCALE_COOKIE}=${locale}; path=/; max-age=${YEAR_SEC}; samesite=lax`;
  if (persist) {
    const token = await getBrowserAccessToken();
    // Не сохранилось в профиле — язык всё равно сменится (cookie), повторится при следующей смене.
    if (token) await updateLocale(token, locale).catch(() => undefined);
  }
  window.location.reload();
}

/**
 * Выбор языка: шапка лендинга, верхняя панель и «Настройки». persist — сохранить и в профиле
 * (язык разборов ИИ и ответов тренера на других устройствах).
 */
export function LocaleSwitcher({
  persist = false,
  compact = false,
  className,
}: {
  persist?: boolean;
  compact?: boolean;
  className?: string;
}) {
  const [pending, setPending] = useState(false);
  const label = getMessages().locale.label;
  const value = currentLocale();

  return (
    <label
      className={cn(
        "text-muted-foreground hover:text-foreground focus-within:ring-ring rounded-control relative inline-flex min-h-10 items-center gap-1.5 px-2 text-sm transition-colors focus-within:ring-2",
        className,
      )}
    >
      <Globe className="pointer-events-none h-4 w-4 shrink-0" aria-hidden="true" />
      <span className="sr-only">{label}</span>
      <select
        value={value}
        disabled={pending}
        aria-label={label}
        onChange={(event) => {
          const next = event.target.value as Locale;
          if (next === value) return;
          setPending(true);
          void chooseLocale(next, persist);
        }}
        className="-ml-6 min-h-10 cursor-pointer appearance-none bg-transparent pr-1 pl-6 font-medium outline-none disabled:cursor-wait"
      >
        {LOCALES.map((locale) => (
          <option key={locale} value={locale} className="bg-card text-foreground">
            {compact ? locale.toUpperCase() : LOCALE_NAMES[locale]}
          </option>
        ))}
      </select>
    </label>
  );
}
