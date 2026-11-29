/**
 * Подсказка надёжности пароля при регистрации и новом пароле. Только подсказка: принимается
 * любой пароль от 8 символов (правило формы), а уровень показывает, что добавить.
 */
export type PasswordHint = "length" | "longer" | "digit" | "case" | "symbol";

export interface PasswordStrength {
  /** 0 — пусто, 1 — слабый, 2 — средний, 3 — хороший, 4 — надёжный. */
  level: 0 | 1 | 2 | 3 | 4;
  /** Чего не хватает, по порядку важности. */
  missing: PasswordHint[];
}

export function passwordStrength(password: string): PasswordStrength {
  if (!password) return { level: 0, missing: [] };
  const missing: PasswordHint[] = [];
  if (password.length < 8) missing.push("length");
  if (!/\d/.test(password)) missing.push("digit");
  if (!(/\p{Ll}/u.test(password) && /\p{Lu}/u.test(password))) missing.push("case");
  if (!/[^\p{L}\d]/u.test(password)) missing.push("symbol");
  if (password.length >= 8 && password.length < 12) missing.push("longer");

  // Короткий пароль — всегда слабый, даже со всеми видами символов.
  if (password.length < 8) return { level: 1, missing };
  const kinds = 3 - missing.filter((hint) => hint !== "longer" && hint !== "length").length;
  const long = password.length >= 12 ? 1 : 0;
  const level = Math.min(4, 1 + kinds + long) as PasswordStrength["level"];
  return { level, missing };
}
