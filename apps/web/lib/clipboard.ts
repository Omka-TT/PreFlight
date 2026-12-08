/**
 * Копирование в буфер обмена: Clipboard API, а если браузер не дал доступ (не та вкладка,
 * запрет в настройках, старый браузер) — запасной способ через выделение текста.
 * false — не получилось: интерфейс просит скопировать вручную, а не молчит.
 */
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return copyWithSelection(text);
  }
}

function copyWithSelection(text: string): boolean {
  if (typeof document === "undefined") return false;
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.opacity = "0";
  document.body.appendChild(area);
  area.select();
  try {
    return document.execCommand("copy");
  } catch {
    return false;
  } finally {
    area.remove();
  }
}
