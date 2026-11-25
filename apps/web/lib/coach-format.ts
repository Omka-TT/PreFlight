/**
 * Разметка ответа тренера: проверенные бэкендом тайм-коды и ссылки на советы становятся
 * кнопками, всё остальное — обычный текст. Непроверенный тайм-код остаётся текстом.
 */

export type Segment =
  | { kind: "text"; text: string }
  | { kind: "timecode"; text: string; seconds: number }
  | { kind: "advice"; adviceId: string };

const TOKEN = /\[совет:([a-z0-9_-]{1,40})\]|(?<![\d:])(\d{1,2}):([0-5]\d)(?![\d:])/g;

// Ссылка перед знаком препинания («ролика [совет:x].») рисовалась значком и оставляла пустое
// место перед точкой: значок переносится за знак. Так же выглядят и старые ответы.
const MARK_BEFORE_PUNCTUATION = /[ \t]*((?:\[совет:[a-z0-9_-]{1,40}\][ \t]*)+)([.,!?;:…]+)/g;

export function segmentMessage(
  source: string,
  timecodes: readonly number[] = [],
  adviceIds: readonly string[] = [],
): Segment[] {
  const content = source.replace(
    MARK_BEFORE_PUNCTUATION,
    (_match, marks: string, punctuation: string) => `${punctuation} ${marks.trim()}`,
  );
  const known = new Set(timecodes.map((value) => Math.round(value)));
  const advice = new Set(adviceIds);
  const segments: Segment[] = [];
  let last = 0;

  const pushText = (text: string) => {
    if (!text) return;
    const previous = segments.at(-1);
    if (previous?.kind === "text") {
      previous.text += text;
    } else {
      segments.push({ kind: "text", text });
    }
  };

  for (const match of content.matchAll(TOKEN)) {
    const index = match.index ?? 0;
    pushText(content.slice(last, index));
    last = index + match[0].length;
    if (match[1] !== undefined) {
      if (advice.has(match[1])) {
        segments.push({ kind: "advice", adviceId: match[1] });
      }
      continue;
    }
    const seconds = Number(match[2]) * 60 + Number(match[3]);
    if (known.has(seconds)) {
      segments.push({ kind: "timecode", text: match[0], seconds });
    } else {
      pushText(match[0]);
    }
  }
  pushText(content.slice(last));
  return segments;
}

export interface MessageMeta {
  kind?: string;
  timecodes: number[];
  adviceIds: string[];
  actions: unknown[];
  replaced: boolean;
  status?: string;
  // Основную модель подменила облегчённая: под ответом пометка проверить числа.
  liteModel: boolean;
}

/** meta сообщения приходит как произвольный JSON: берём только ожидаемые поля. */
export function readMeta(meta: Record<string, unknown> | undefined): MessageMeta {
  const value = meta ?? {};
  const numbers = Array.isArray(value.timecodes)
    ? value.timecodes.filter((item): item is number => typeof item === "number")
    : [];
  const ids = Array.isArray(value.advice_ids)
    ? value.advice_ids.filter((item): item is string => typeof item === "string")
    : [];
  return {
    kind: typeof value.kind === "string" ? value.kind : undefined,
    timecodes: numbers,
    adviceIds: ids,
    actions: Array.isArray(value.actions) ? value.actions : [],
    replaced: value.replaced === true,
    status: typeof value.status === "string" ? value.status : undefined,
    liteModel: typeof value.lite_substitute === "string" && value.lite_substitute.length > 0,
  };
}
