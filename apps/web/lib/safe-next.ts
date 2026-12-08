/**
 * Куда вести после входа по ссылке. Только свои пути: «//evil.example» и полные адреса
 * уводили бы со страницы входа наружу.
 */
export function safeNext(value: string | null): string {
  if (!value || !value.startsWith("/") || value.startsWith("//") || value.includes("\\")) {
    return "/home";
  }
  return value;
}
