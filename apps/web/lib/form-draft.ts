/**
 * Черновик формы в sessionStorage вкладки: несохранённые поля переживают смену языка и
 * случайное обновление страницы, а закрытие вкладки их стирает. Только простые данные формы
 * (JSON); файлы сюда не кладутся. Хранилище недоступно (приватный режим, квота) — черновика
 * просто нет, форма работает как раньше.
 */

const PREFIX = "preflight:draft:";

function storage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.sessionStorage;
  } catch {
    return null;
  }
}

/** Черновик по ключу; parse проверяет форму данных и возвращает null для чужих или старых. */
export function readDraft<T>(key: string, parse: (value: unknown) => T | null): T | null {
  const raw = storage()?.getItem(PREFIX + key);
  if (!raw) return null;
  try {
    return parse(JSON.parse(raw));
  } catch {
    return null;
  }
}

export function writeDraft(key: string, value: unknown): void {
  try {
    storage()?.setItem(PREFIX + key, JSON.stringify(value));
  } catch {
    // Квота или запрет хранилища: черновик не сохраняется, форма продолжает работать.
  }
}

export function clearDraft(key: string): void {
  try {
    storage()?.removeItem(PREFIX + key);
  } catch {
    // См. writeDraft.
  }
}
