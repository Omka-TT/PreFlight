/**
 * Выделения в ответе тренера: модель пишет ==фраза== (ключевая фраза) и ==!фраза== (главная
 * мысль), бэкенд оставляет не больше трёх и один акцент (services/agent/highlights.py).
 * Здесь метки разбираются в части текста — без HTML: интерфейс рисует их React-элементами,
 * текст модели остаётся текстом.
 */

export type HighlightStyle = "marker" | "gradient" | "accent";

export type TextPart =
  | { kind: "plain"; text: string }
  | { kind: "highlight"; text: string; style: HighlightStyle; index: number };

const MARK = /==(!?)([^=\n]{1,300}?)==/g;
const LOOSE = /==!?/g;
// Пункт списка: «1) …», «2. …», «- …», «• …» в начале строки — там выделение тоньше
// (градиентная линия), чтобы список не превращался в полосатый.
const LIST_ITEM = /^\s*(?:\d{1,2}[).]|[-•–])\s/;
export const MAX_HIGHLIGHTS = 3;

function lineStart(text: string, at: number): number {
  return text.lastIndexOf("\n", at - 1) + 1;
}

/**
 * Части ответа. Во время потока (streaming) выделения не рисуются: незакрытая метка «==»
 * в конце ещё пишущегося текста и закрытые пары просто убираются — линия прорисуется один раз,
 * когда ответ готов. Лишние (больше трёх) и пустые выделения становятся обычным текстом.
 */
export function parseHighlights(source: string, { streaming = false } = {}): TextPart[] {
  if (streaming) {
    const text = stripHighlights(source);
    return text ? [{ kind: "plain", text }] : [];
  }
  const parts: TextPart[] = [];
  let last = 0;
  let count = 0;
  let accents = 0;
  const pushPlain = (text: string) => {
    if (!text) return;
    const previous = parts.at(-1);
    if (previous?.kind === "plain") previous.text += text;
    else parts.push({ kind: "plain", text });
  };
  for (const match of source.matchAll(MARK)) {
    const at = match.index ?? 0;
    pushPlain(source.slice(last, at).replace(LOOSE, ""));
    last = at + match[0].length;
    const text = match[2] ?? "";
    if (!text.trim() || count >= MAX_HIGHLIGHTS) {
      pushPlain(text);
      continue;
    }
    const accent = match[1] === "!" && accents === 0;
    accents += accent ? 1 : 0;
    const inList = LIST_ITEM.test(source.slice(lineStart(source, at), at + 1));
    parts.push({
      kind: "highlight",
      text,
      style: accent ? "accent" : inList ? "gradient" : "marker",
      index: count,
    });
    count += 1;
  }
  pushPlain(source.slice(last).replace(LOOSE, ""));
  return parts;
}

/** Текст без меток: для потока, копирования и всего, где выделения не рисуются. */
export function stripHighlights(source: string): string {
  // Незакрытая метка «==» или «==!» — ещё пишется; одиночный «=» в самом конце — её начало.
  return source.replace(MARK, "$2").replace(LOOSE, "").replace(/=$/, "");
}

// Свежие ответы (пришли в этой вкладке только что): их выделения прорисовываются один раз.
// История и повторное открытие панели — сразу целиком. Время, а не «показано ли уже»: в
// режиме разработки React вызывает инициализаторы дважды.
const FRESH_MS = 5_000;
const fresh = new Map<string, number>();

export function markFreshAnswer(messageId: string, now: number = Date.now()): void {
  fresh.set(messageId, now);
}

export function isFreshAnswer(messageId: string, now: number = Date.now()): boolean {
  const at = fresh.get(messageId);
  if (at === undefined) return false;
  if (now - at > FRESH_MS) {
    fresh.delete(messageId);
    return false;
  }
  return true;
}
