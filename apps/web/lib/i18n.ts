import { use } from "react";

import en from "@/messages/en.json";
import ky from "@/messages/ky.json";
import ru from "@/messages/ru.json";
import { LocaleContext } from "@/lib/locale-context";

/**
 * Тексты интерфейса на трёх языках (этап 3, решение владельца 30.11.2026): кыргызский, русский,
 * английский. Юридические документы (раздел legal) — тоже на трёх языках (с 05.12.2026).
 *
 * getMessages(locale) — словарь нужного языка. getMessages() без аргумента — «ленивый» словарь:
 * язык выбирается в момент чтения строки, поэтому `const text = getMessages().review` на уровне
 * модуля работает для любого пользователя:
 * - в браузере — язык страницы (<html lang>); смена языка — setBrowserLocale и обновление
 *   данных страницы без перезагрузки (спринт 08.12.2026: файлы и формы не теряются);
 * - при серверной отрисовке клиентских компонентов — LocaleContext запроса (LocaleProvider);
 * - в серверных компонентах контекста нет: там язык передаётся явно (lib/locale-server.ts).
 */
export type Messages = typeof ru;

export const LOCALES = ["ky", "ru", "en"] as const;
export type Locale = (typeof LOCALES)[number];
export const defaultLocale: Locale = "ru";
export const LOCALE_COOKIE = "locale";

const dictionaries: Record<Locale, Messages> = {
  ru,
  en: en as Messages,
  ky: ky as Messages,
};

export function isLocale(value: unknown): value is Locale {
  return typeof value === "string" && (LOCALES as readonly string[]).includes(value);
}

let browserLocale: Locale | null = null;

/**
 * Сменить язык интерфейса в браузере без перезагрузки: следующие отрисовки читают строки
 * нового языка. Перерисовку и новые данные с сервера запускает вызывающий (useChangeLocale).
 */
export function setBrowserLocale(locale: Locale): void {
  browserLocale = locale;
  if (typeof document !== "undefined") document.documentElement.lang = locale;
}

/** Язык, на котором сейчас рисуется интерфейс (см. описание модуля). */
export function currentLocale(): Locale {
  if (typeof window !== "undefined") {
    if (browserLocale === null) {
      const lang = document.documentElement.lang;
      browserLocale = isLocale(lang) ? lang : defaultLocale;
    }
    return browserLocale;
  }
  try {
    // Только во время отрисовки (серверная отрисовка клиентского компонента).
    // Намеренно не в компоненте: вызывается только во время отрисовки, а вне её use()
    // бросает исключение, и срабатывает запасной язык ниже.
    // eslint-disable-next-line react-hooks/rules-of-hooks
    const value = use(LocaleContext);
    return isLocale(value) ? value : defaultLocale;
  } catch {
    return defaultLocale;
  }
}

function resolve(locale: Locale, path: readonly PropertyKey[]): unknown {
  let value: unknown = dictionaries[locale];
  for (const key of path) {
    if (value === null || value === undefined) return undefined;
    value = (value as Record<PropertyKey, unknown>)[key];
  }
  return value;
}

const proxies = new Map<string, unknown>();

/** Узел словаря по пути: объекты и массивы — снова узлы, строки и числа — из текущего языка. */
function node(path: readonly PropertyKey[]): unknown {
  const id = path.map(String).join("\u0000");
  const cached = proxies.get(id);
  if (cached) return cached;
  const target = Array.isArray(resolve(defaultLocale, path)) ? [] : {};
  const proxy = new Proxy(target, {
    get(_target, key) {
      const shape = resolve(defaultLocale, path);
      const ownKey =
        shape !== null &&
        typeof shape === "object" &&
        Object.prototype.hasOwnProperty.call(shape, key);
      if (ownKey) {
        const child = (shape as Record<PropertyKey, unknown>)[key];
        if (child !== null && typeof child === "object") return node([...path, key]);
        return resolve(currentLocale(), [...path, key]) ?? child;
      }
      // Методы массивов и прочее (map, length, Symbol.iterator) — у словаря текущего языка.
      const actual = resolve(currentLocale(), path) as Record<PropertyKey, unknown> | undefined;
      const value = actual?.[key];
      return typeof value === "function" ? value.bind(actual) : value;
    },
    has(_target, key) {
      const actual = resolve(currentLocale(), path);
      return actual !== null && typeof actual === "object" && key in actual;
    },
    ownKeys() {
      const actual = resolve(currentLocale(), path);
      return actual !== null && typeof actual === "object" ? Reflect.ownKeys(actual) : [];
    },
    getOwnPropertyDescriptor(_target, key) {
      const actual = resolve(currentLocale(), path);
      if (actual === null || typeof actual !== "object") return undefined;
      const descriptor = Object.getOwnPropertyDescriptor(actual, key);
      return descriptor ? { ...descriptor, configurable: true } : undefined;
    },
  });
  proxies.set(id, proxy);
  return proxy;
}

const lazyMessages = node([]) as Messages;

/** Словарь языка locale; без аргумента — язык текущего пользователя (см. описание модуля). */
export function getMessages(locale?: Locale): Messages {
  return locale === undefined ? lazyMessages : dictionaries[locale];
}

/** Подставляет значения в шаблон вида «Привет, {name}». Неизвестные ключи остаются как есть. */
export function formatMessage(template: string, values: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (match, key: string) => {
    const value = values[key];
    return value === undefined ? match : String(value);
  });
}

/** Язык из заголовка Accept-Language (первый из поддерживаемых) или null. */
export function localeFromAcceptLanguage(header: string | null | undefined): Locale | null {
  for (const part of (header ?? "").split(",")) {
    const code = part.trim().split(";")[0]?.split("-")[0]?.toLowerCase();
    if (isLocale(code)) return code;
  }
  return null;
}
