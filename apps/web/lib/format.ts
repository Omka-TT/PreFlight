import { currentLocale, type Locale } from "@/lib/i18n";

/** Языки для Intl: даты и числа в формате языка пользователя. */
const INTL_LOCALES: Record<Locale, string> = { ky: "ky-KG", ru: "ru-RU", en: "en-US" };

export function intlLocale(locale: Locale = currentLocale()): string {
  return INTL_LOCALES[locale];
}

// Многие сборки браузеров (и Node) не знают кыргызских дат и молча показывают русские:
// тогда дата собирается здесь — «29-декабрь, 2026-ж.», «29-дек.», «29-декабрь, 14:05».
const KY_MONTHS = [
  "январь",
  "февраль",
  "март",
  "апрель",
  "май",
  "июнь",
  "июль",
  "август",
  "сентябрь",
  "октябрь",
  "ноябрь",
  "декабрь",
];
const KY_MONTHS_SHORT = [
  "янв.",
  "фев.",
  "мар.",
  "апр.",
  "май",
  "июн.",
  "июл.",
  "авг.",
  "сен.",
  "окт.",
  "ноя.",
  "дек.",
];

let kySupported: boolean | null = null;
function browserKnowsKyrgyz(): boolean {
  if (kySupported === null) {
    try {
      kySupported = Intl.DateTimeFormat.supportedLocalesOf(["ky"]).length > 0;
    } catch {
      kySupported = false;
    }
  }
  return kySupported;
}

function formatKyrgyz(date: Date, options: Intl.DateTimeFormatOptions): string {
  const timeZone = options.timeZone;
  const parts = new Intl.DateTimeFormat("en-GB", {
    year: "numeric",
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    timeZone,
  }).formatToParts(date);
  const part = (type: string) => parts.find((item) => item.type === type)?.value ?? "";
  const month = Number(part("month")) - 1;
  const short = options.month === "short" || options.dateStyle === "medium";
  const withYear = options.year !== undefined || options.dateStyle !== undefined;
  const withTime =
    options.timeStyle !== undefined || options.hour !== undefined || options.minute !== undefined;
  // Неразрывный дефис (U+2011): «2026-ж.» и «29-декабрь» не разрываются переносом строки.
  let text = `${Number(part("day"))}‑${(short ? KY_MONTHS_SHORT : KY_MONTHS)[month] ?? ""}`;
  if (withYear) text += `, ${part("year")}‑ж.`;
  if (withTime) text += `, ${part("hour")}:${part("minute")}`;
  return text;
}

/**
 * Форматтер даты, который берёт язык в момент вызова: его можно создать на уровне модуля
 * (как раньше `new Intl.DateTimeFormat("ru-RU", …)`), а формат будет на языке пользователя.
 */
export function dateFormat(options: Intl.DateTimeFormatOptions): { format(date: Date): string } {
  const cache = new Map<string, Intl.DateTimeFormat>();
  return {
    format(date) {
      const locale = currentLocale();
      if (locale === "ky" && !browserKnowsKyrgyz()) return formatKyrgyz(date, options);
      const tag = intlLocale(locale);
      let formatter = cache.get(tag);
      if (!formatter) {
        formatter = new Intl.DateTimeFormat(tag, options);
        cache.set(tag, formatter);
      }
      return formatter.format(date);
    },
  };
}

/** То же для чисел (у кыргызского формат как у русского: пробел между тысячами, запятая). */
export function numberFormat(options?: Intl.NumberFormatOptions): {
  format(value: number): string;
} {
  const cache = new Map<string, Intl.NumberFormat>();
  return {
    format(value) {
      const locale = currentLocale();
      const tag = locale === "ky" && !browserKnowsKyrgyz() ? "ru-RU" : intlLocale(locale);
      let formatter = cache.get(tag);
      if (!formatter) {
        formatter = new Intl.NumberFormat(tag, options);
        cache.set(tag, formatter);
      }
      return formatter.format(value);
    },
  };
}
