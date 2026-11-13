import ru from "@/messages/ru.json";

export type Messages = typeof ru;

const dictionaries = { ru } as const;

export type Locale = keyof typeof dictionaries;

export const defaultLocale: Locale = "ru";

/** Возвращает словарь переводов. Английский добавится отдельным файлом messages/en.json. */
export function getMessages(locale: Locale = defaultLocale): Messages {
  return dictionaries[locale];
}

/** Подставляет значения в шаблон вида «Привет, {name}». Неизвестные ключи остаются как есть. */
export function formatMessage(template: string, values: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (match, key: string) => {
    const value = values[key];
    return value === undefined ? match : String(value);
  });
}
