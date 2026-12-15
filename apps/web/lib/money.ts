import { numberFormat } from "@/lib/format";
import { getMessages } from "@/lib/i18n";

// Знак валюты перед числом: «$140». Остальные — словом после числа: «1000 сом».
const PREFIX: Record<string, string> = { USD: "$", EUR: "€" };
const amountFormat = numberFormat({ maximumFractionDigits: 2 });

/** Сумма с валютой платежа или предложения (config/plans.yaml, billing.offer.currency). */
export function formatMoney(amount: number, currency: string): string {
  const number = amountFormat.format(amount);
  const prefix = PREFIX[currency];
  if (prefix) return `${prefix}${number}`;
  const names = getMessages().landing.currency as Record<string, string>;
  return `${number} ${names[currency] ?? currency}`;
}

/** Срок словами: год — «в год», иначе «за N дней». */
export function isYear(days: number): boolean {
  return days >= 365 && days <= 366;
}

/** Проверки обновляются помесячно (billing.offer.reviews_every_days = 30). */
export function isMonthly(everyDays: number | null | undefined): boolean {
  return everyDays === 30;
}

/** Сумма частями для крупной цены: знак перед числом («$») или слово после («сом»). */
export function moneyParts(
  amount: number,
  currency: string,
): { prefix: string; number: string; suffix: string } {
  const number = amountFormat.format(amount);
  const prefix = PREFIX[currency];
  if (prefix) return { prefix, number, suffix: "" };
  const names = getMessages().landing.currency as Record<string, string>;
  return { prefix: "", number, suffix: names[currency] ?? currency };
}
