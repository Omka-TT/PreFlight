/**
 * Русское склонение после числа: 1 проверка, 2 проверки, 5 проверок.
 * forms — [для 1, для 2-4, для 5-20].
 */
export function pluralRu(
  count: number,
  forms: readonly [string, string, string] | string[],
): string {
  const n = Math.abs(Math.trunc(count));
  const tens = n % 100;
  const ones = n % 10;
  if (tens >= 11 && tens <= 14) return forms[2] ?? "";
  if (ones === 1) return forms[0] ?? "";
  if (ones >= 2 && ones <= 4) return forms[1] ?? "";
  return forms[2] ?? "";
}

/** «3 проверки», «21 сообщение». */
export function countRu(
  count: number,
  forms: readonly [string, string, string] | string[],
): string {
  return `${count} ${pluralRu(count, forms)}`;
}

/**
 * Длина ролика после «до»: «до 90 секунд», «до 3 минут». Формы — родительный падеж:
 * [для 1 («до 1 минуты»), для 2-4, для остальных].
 */
export function durationRu(
  seconds: number,
  units: { seconds: readonly string[] | string[]; minutes: readonly string[] | string[] },
): string {
  if (seconds >= 60 && seconds % 60 === 0) {
    const minutes = seconds / 60;
    return `${minutes} ${minutes % 10 === 1 && minutes % 100 !== 11 ? units.minutes[0] : units.minutes[2]}`;
  }
  return `${seconds} ${seconds % 10 === 1 && seconds % 100 !== 11 ? units.seconds[0] : units.seconds[2]}`;
}
