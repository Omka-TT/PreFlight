import type React from "react";

/** Прокрутка к блоку: плавная, а при «меньше движения» в системе — сразу. */
export function scrollBehavior(): ScrollBehavior {
  return prefersReducedMotion() ? "auto" : "smooth";
}

export function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

/**
 * Смена темы: снимок «до» мягко перетекает в «после» (View Transitions, 180 мс). Без поддержки
 * в браузере и при «меньше движения» — сразу.
 */
export function switchTheme(apply: () => void): void {
  const doc = typeof document === "undefined" ? null : document;
  if (!doc || prefersReducedMotion() || typeof doc.startViewTransition !== "function") {
    apply();
    return;
  }
  doc.startViewTransition(apply);
}

/** Шаг поочерёдного появления: номер элемента для утилиты stagger (не больше 8 с задержкой). */
export function staggerStyle(index: number): React.CSSProperties {
  return { "--i": Math.min(index, 7) } as React.CSSProperties;
}

const SEEN_REPORTS_KEY = "preflight-seen-reports";
const SEEN_REPORTS_MAX = 200;

/**
 * Первый ли это показ отчёта в этом браузере (число балла считается от нуля только тогда).
 * Хранилище браузера недоступно — считаем, что не первый: лишняя анимация хуже её отсутствия.
 */
const firstShows = new Map<string, boolean>();

export function firstShowOfReport(reportId: string): boolean {
  const known = firstShows.get(reportId);
  if (known !== undefined) return known;
  const result = rememberReport(reportId);
  firstShows.set(reportId, result);
  return result;
}

function rememberReport(reportId: string): boolean {
  try {
    const seen: string[] = JSON.parse(window.localStorage.getItem(SEEN_REPORTS_KEY) ?? "[]");
    if (seen.includes(reportId)) return false;
    const next = [...seen, reportId].slice(-SEEN_REPORTS_MAX);
    window.localStorage.setItem(SEEN_REPORTS_KEY, JSON.stringify(next));
    return true;
  } catch {
    return false;
  }
}
