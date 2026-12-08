import { currentLocale, type Locale } from "@/lib/i18n";

type Forms = readonly [string, string, string] | readonly string[];

/**
 * Форма слова после числа на языке пользователя. forms — [для 1, для 2-4, для 5-20]:
 * - ru: 1 проверка, 2 проверки, 5 проверок;
 * - en: 1 check, 2 checks (forms[0] и forms[1]);
 * - ky: после числа слово не меняется (3 текшерүү) — forms[0].
 */
export function plural(count: number, forms: Forms, locale: Locale = currentLocale()): string {
  if (locale === "ky") return forms[0] ?? "";
  if (locale === "en") return (Math.abs(count) === 1 ? forms[0] : forms[1]) ?? "";
  return pluralRu(count, forms);
}

/** Русские правила: 1 проверка, 2 проверки, 5 проверок, 11 проверок, 21 проверка. */
export function pluralRu(count: number, forms: Forms): string {
  const n = Math.abs(Math.trunc(count));
  const tens = n % 100;
  const ones = n % 10;
  if (tens >= 11 && tens <= 14) return forms[2] ?? "";
  if (ones === 1) return forms[0] ?? "";
  if (ones >= 2 && ones <= 4) return forms[1] ?? "";
  return forms[2] ?? "";
}

/** «3 проверки», «21 сообщение», «3 checks», «3 текшерүү». */
export function countRu(count: number, forms: Forms, locale: Locale = currentLocale()): string {
  return `${count} ${plural(count, forms, locale)}`;
}

/**
 * Длина ролика после «до»: «до 90 секунд», «до 3 минут», «up to 3 minutes», «3 мүнөткө чейин».
 * По-русски формы — родительный падеж: [для 1 («до 1 минуты»), для 2-4, для остальных].
 */
export function durationRu(
  seconds: number,
  units: { seconds: Forms; minutes: Forms },
  locale: Locale = currentLocale(),
): string {
  const whole = seconds >= 60 && seconds % 60 === 0;
  const count = whole ? seconds / 60 : seconds;
  const forms = whole ? units.minutes : units.seconds;
  if (locale !== "ru") return `${count} ${plural(count, forms, locale)}`;
  return `${count} ${count % 10 === 1 && count % 100 !== 11 ? forms[0] : forms[2]}`;
}
