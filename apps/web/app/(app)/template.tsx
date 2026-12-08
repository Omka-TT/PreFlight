import type { ReactNode } from "react";

/**
 * Появление страницы при переходе (template создаётся заново на каждой странице).
 * Только прозрачность: transform на этом блоке сделал бы его точкой отсчёта для
 * position: fixed, и панель тренера с диалогами уехали бы вместе со страницей.
 */
export default function AppTemplate({ children }: Readonly<{ children: ReactNode }>) {
  return <div className="animate-fade-in">{children}</div>;
}
