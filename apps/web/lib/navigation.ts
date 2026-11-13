/** Активен ли пункт меню для текущего адреса (сам раздел или вложенная страница). */
export function isActivePath(pathname: string, href: string): boolean {
  return pathname === href || pathname.startsWith(`${href}/`);
}
