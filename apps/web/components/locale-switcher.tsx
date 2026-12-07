"use client";

import { AnimatePresence, motion } from "framer-motion";
import { Check, ChevronDown, Globe, LoaderCircle } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  useTransition,
  type KeyboardEvent,
} from "react";

import { updateLocale } from "@/lib/api-client";
import {
  LOCALE_COOKIE,
  LOCALES,
  currentLocale,
  getMessages,
  setBrowserLocale,
  type Locale,
} from "@/lib/i18n";
import { getBrowserAccessToken } from "@/lib/supabase/token";
import { cn } from "@/lib/utils";

/** Названия языков — на самих языках: человек находит свой, даже не понимая текущий. */
export const LOCALE_NAMES: Record<Locale, string> = {
  ky: "Кыргызча",
  ru: "Русский",
  en: "English",
};
const YEAR_SEC = 60 * 60 * 24 * 365;
/** Появление меню: 150 мс, сдвиг сверху и лёгкое увеличение (полировка 01.12.2026). */
export const MENU_MOTION = {
  initial: { opacity: 0, y: -6, scale: 0.96 },
  animate: { opacity: 1, y: 0, scale: 1 },
  exit: { opacity: 0, y: -6, scale: 0.96 },
  transition: { duration: 0.15, ease: [0.16, 1, 0.3, 1] },
} as const;

/**
 * Запоминает язык в cookie (и в профиле, если вошёл) и переключает интерфейс без перезагрузки
 * страницы. До 08.12.2026 страница перезагружалась, и пропадали выбранный файл чека и
 * несохранённые поля форм.
 */
export async function chooseLocale(locale: Locale, persist: boolean): Promise<void> {
  document.cookie = `${LOCALE_COOKIE}=${locale}; path=/; max-age=${YEAR_SEC}; samesite=lax`;
  setBrowserLocale(locale);
  if (persist) {
    const token = await getBrowserAccessToken();
    // Не сохранилось в профиле — язык всё равно сменится (cookie), повторится при следующей смене.
    if (token) await updateLocale(token, locale).catch(() => undefined);
  }
}

/** Перезапросить ли запрос при смене языка: запросы-записи и ссылки на видео — нет. */
export function refetchOnLocaleChange(query: { meta?: Record<string, unknown> }): boolean {
  return query.meta?.keepOnLocaleChange !== true;
}

/**
 * Смена языка с обновлением экрана: серверная часть страницы приходит заново (router.refresh,
 * без перезагрузки — состояние клиентских компонентов сохраняется), данные с сервера с текстами
 * на языке запроса перезапрашиваются. Возвращает признак «идёт смена».
 */
export function useChangeLocale(): [
  pending: boolean,
  change: (locale: Locale, persist: boolean) => Promise<void>,
] {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [pending, startTransition] = useTransition();
  const change = useCallback(
    async (locale: Locale, persist: boolean) => {
      await chooseLocale(locale, persist);
      startTransition(() => router.refresh());
      // Запросы-записи (открытие платежа) помечены keepOnLocaleChange и не повторяются.
      await queryClient.invalidateQueries({ predicate: refetchOnLocaleChange });
    },
    [router, queryClient],
  );
  return [pending, change];
}

/**
 * Выбор языка: шапка лендинга, верхняя панель и «Настройки». persist — сохранить и в профиле
 * (язык разборов ИИ и ответов тренера на других устройствах). Своё меню вместо системного
 * списка: закрывается по клику вне меню и Escape, стрелки переводят выбор.
 */
export function LocaleSwitcher({
  persist = false,
  compact = false,
  align = "end",
  className,
}: {
  persist?: boolean;
  compact?: boolean;
  align?: "start" | "end";
  className?: string;
}) {
  const label = getMessages().locale.label;
  const value = currentLocale();
  const menuId = useId();
  const rootRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const optionRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState<Locale | null>(null);
  const [, changeLocale] = useChangeLocale();

  useEffect(() => {
    if (!open) return;
    function onPointer(event: PointerEvent) {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener("pointerdown", onPointer);
    // Фокус на текущем языке: с клавиатуры сразу видно, где выбор.
    optionRefs.current[LOCALES.indexOf(value)]?.focus();
    return () => document.removeEventListener("pointerdown", onPointer);
  }, [open, value]);

  function close() {
    setOpen(false);
    buttonRef.current?.focus();
  }

  function pick(locale: Locale) {
    if (locale === value) {
      close();
      return;
    }
    if (pending) return; // повторное нажатие во время смены не запускает вторую
    setPending(locale);
    void changeLocale(locale, persist).finally(() => {
      setPending(null);
      setOpen(false);
    });
  }

  function onMenuKey(event: KeyboardEvent<HTMLDivElement>) {
    const index = optionRefs.current.findIndex((item) => item === document.activeElement);
    if (event.key === "Escape") {
      event.preventDefault();
      close();
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      const next = (index + step + LOCALES.length) % LOCALES.length;
      optionRefs.current[next]?.focus();
    } else if (event.key === "Tab") {
      setOpen(false);
    }
  }

  return (
    <div ref={rootRef} className={cn("relative inline-flex", className)}>
      <button
        ref={buttonRef}
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        aria-label={`${label}: ${LOCALE_NAMES[value]}`}
        onClick={() => setOpen((state) => !state)}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown" && !open) {
            event.preventDefault();
            setOpen(true);
          }
        }}
        className="text-muted-foreground hover:text-foreground focus-visible:ring-ring rounded-control inline-flex min-h-10 cursor-pointer items-center gap-1.5 px-2 text-sm font-medium transition-colors duration-200 focus-visible:ring-2 focus-visible:outline-none"
      >
        <Globe className="h-4 w-4 shrink-0" aria-hidden="true" />
        <span>{compact ? value.toUpperCase() : LOCALE_NAMES[value]}</span>
        <ChevronDown
          className={cn("h-3.5 w-3.5 transition-transform duration-200", open && "rotate-180")}
          aria-hidden="true"
        />
      </button>
      <AnimatePresence>
        {open ? (
          <motion.div
            key="menu"
            id={menuId}
            role="listbox"
            aria-label={label}
            onKeyDown={onMenuKey}
            {...MENU_MOTION}
            className={cn(
              "popover absolute top-full z-50 mt-2 w-48 p-1",
              align === "end" ? "right-0 origin-top-right" : "left-0 origin-top-left",
            )}
          >
            {LOCALES.map((locale, index) => {
              const active = locale === value;
              return (
                <button
                  key={locale}
                  ref={(node) => {
                    optionRefs.current[index] = node;
                  }}
                  type="button"
                  role="option"
                  aria-selected={active}
                  disabled={pending !== null}
                  onClick={() => pick(locale)}
                  className={cn(
                    "hover:bg-muted focus-visible:bg-muted flex min-h-10 w-full cursor-pointer items-center gap-2 rounded-lg px-3 text-left text-sm transition-colors duration-150 outline-none disabled:cursor-wait",
                    active ? "text-foreground font-medium" : "text-muted-foreground",
                  )}
                >
                  <span className="flex-1">
                    {LOCALE_NAMES[locale]}{" "}
                    <span className="text-muted-foreground text-xs">({locale.toUpperCase()})</span>
                  </span>
                  {pending === locale ? (
                    <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
                  ) : active ? (
                    <Check className="text-primary h-4 w-4" aria-hidden="true" />
                  ) : null}
                </button>
              );
            })}
          </motion.div>
        ) : null}
      </AnimatePresence>
    </div>
  );
}
