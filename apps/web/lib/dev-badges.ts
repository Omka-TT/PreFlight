/**
 * Плашки режима разработки (например «Лимиты выключены») видны только при
 * NEXT_PUBLIC_SHOW_DEV_BADGES=true (решение владельца 29.11.2026). По умолчанию скрыты.
 */
export function showDevBadges(): boolean {
  return process.env.NEXT_PUBLIC_SHOW_DEV_BADGES === "true";
}
