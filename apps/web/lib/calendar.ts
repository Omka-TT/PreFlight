/**
 * Даты контент-плана: строка «ГГГГ-ММ-ДД» в местном времени автора, неделя с понедельника.
 * Часовые пояса не участвуют: дата публикации — та, что автор видит у себя.
 */

export function isoDate(date: Date): string {
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

export function parseIsoDate(value: string): Date {
  const [year, month, day] = value.split("-").map(Number);
  return new Date(year ?? 1970, (month ?? 1) - 1, day ?? 1);
}

export function addDays(date: Date, days: number): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() + days);
}

/** Понедельник недели, в которую входит дата. */
export function startOfWeek(date: Date): Date {
  const shift = (date.getDay() + 6) % 7;
  return addDays(date, -shift);
}

export function startOfMonth(date: Date): Date {
  return new Date(date.getFullYear(), date.getMonth(), 1);
}

export function addMonths(date: Date, months: number): Date {
  return new Date(date.getFullYear(), date.getMonth() + months, 1);
}

/** Сетка месяца: полные недели с понедельника, 5-6 строк по 7 дней. */
export function monthGrid(month: Date): Date[][] {
  const first = startOfWeek(startOfMonth(month));
  const last = new Date(month.getFullYear(), month.getMonth() + 1, 0);
  const weeks: Date[][] = [];
  for (let day = first; day <= last || weeks.length === 0;) {
    const week = Array.from({ length: 7 }, (_, index) => addDays(day, index));
    weeks.push(week);
    day = addDays(day, 7);
  }
  return weeks;
}

/** Период запроса к API для сетки месяца (до 42 дней, лимит API — 62). */
export function gridRange(month: Date): { from: string; to: string } {
  const weeks = monthGrid(month);
  const lastWeek = weeks[weeks.length - 1] ?? [];
  return { from: isoDate(weeks[0]?.[0] ?? month), to: isoDate(lastWeek[6] ?? month) };
}
