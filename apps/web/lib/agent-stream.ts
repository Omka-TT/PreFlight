/**
 * Поток ответа тренера: fetch с токеном в заголовке и чтение NDJSON (один JSON на строку).
 * EventSource не подходит: он не умеет POST и заголовок Authorization.
 */
import { currentLocale } from "@/lib/i18n";
import {
  getApiBaseUrl,
  networkErrorMessage,
  readErrorDetail,
  type ApiResult,
} from "@/lib/api-client";
import type { ChatMessage, ChatRequest } from "@/lib/api-types";

export interface ActionCard {
  id: string;
  kind: "recheck" | "log_result";
  project_id: string;
  project_title?: string;
  // Только для log_result: цифры, которые сохранятся после подтверждения.
  version_number?: number;
  platform?: "tiktok" | "youtube_shorts" | "instagram_reels";
  views_48h?: number | null;
  views_7d?: number | null;
  status: "pending" | "confirmed" | "declined" | "expired";
  expires_at?: string;
}

/** Сообщения тренеру в текущем окне: оплаченный период (Creator, Pro) или календарный
 * месяц UTC (Free). Считает и проверяет только бэкенд. */
export interface CoachUsageNow {
  used: number;
  limit: number;
  left: number;
  window: "month" | "period";
  // Когда лимит обновится (ISO, UTC).
  resets_at: string;
  // Лимит выключен переключателем разработки LIMITS_DISABLED.
  unlimited?: boolean;
}

export type AgentEvent =
  | { type: "start"; run_id: string }
  | { type: "text"; delta: string }
  | { type: "tool"; name: string; label: string; status: "start" | "done" }
  | { type: "action"; action: ActionCard }
  | { type: "retract" }
  // Поток оборвался посреди ответа: тренер пишет его заново, показанный текст остаётся.
  | { type: "rewriting" }
  // Весь показанный текст заменяется новым вариантом.
  | { type: "replace"; text: string }
  | { type: "pending" }
  | { type: "done"; message: ChatMessage; usage: CoachUsageNow }
  | { type: "error"; code?: string; message: string; retryable: boolean };

const KNOWN_TYPES = new Set([
  "start",
  "text",
  "tool",
  "action",
  "retract",
  "rewriting",
  "replace",
  "pending",
  "done",
  "error",
]);

function parseLine(line: string): AgentEvent | null {
  const trimmed = line.trim();
  if (!trimmed) {
    return null;
  }
  try {
    const value: unknown = JSON.parse(trimmed);
    if (typeof value === "object" && value !== null && "type" in value) {
      const type = (value as { type: unknown }).type;
      if (typeof type === "string" && KNOWN_TYPES.has(type)) {
        return value as AgentEvent;
      }
    }
  } catch {
    // Обрывок строки или мусор: пропускаем.
  }
  return null;
}

/** Читает поток по строкам; строка может прийти в нескольких кусках. */
export async function readNdjson(
  body: ReadableStream<Uint8Array>,
  onEvent: (event: AgentEvent) => void,
  onChunk: () => void = () => undefined,
  signal?: AbortSignal,
): Promise<void> {
  const reader = body.getReader();
  // Прерванный запрос закрывает и чтение: иначе read() может ждать вечно.
  signal?.addEventListener("abort", () => void reader.cancel().catch(() => undefined), {
    once: true,
  });
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) {
      break;
    }
    onChunk();
    buffer += decoder.decode(value, { stream: true });
    let newline = buffer.indexOf("\n");
    while (newline >= 0) {
      const event = parseLine(buffer.slice(0, newline));
      buffer = buffer.slice(newline + 1);
      if (event) {
        onEvent(event);
      }
      newline = buffer.indexOf("\n");
    }
  }
  buffer += decoder.decode();
  const last = parseLine(buffer);
  if (last) {
    onEvent(last);
  }
}

export interface StreamOptions {
  signal?: AbortSignal;
  onEvent: (event: AgentEvent) => void;
  fetchImpl?: typeof fetch;
  /** Сколько ждать следующих данных потока; по умолчанию STREAM_IDLE_MS. */
  idleMs?: number;
}

/**
 * Сторож потока: сервер укладывает ответ тренера в 35 с (answer_deadline_sec, 07.12.2026), поэтому
 * тишина дольше 50 с — это оборванная связь (телефон сменил сеть, прокси повис). Запрос
 * прерывается, и вместо вечного «Продюсер думает…» видна ошибка с «Повторить».
 */
export const STREAM_IDLE_MS = 50_000;
export const STREAM_TIMEOUT = "timeout";

async function postStream(
  path: string,
  token: string,
  body: unknown,
  options: StreamOptions,
): Promise<ApiResult<void>> {
  const doFetch = options.fetchImpl ?? fetch;
  const idle = new AbortController();
  const idleMs = options.idleMs ?? STREAM_IDLE_MS;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const touch = () => {
    clearTimeout(timer);
    timer = setTimeout(() => idle.abort(), idleMs);
  };
  const forward = () => idle.abort();
  options.signal?.addEventListener("abort", forward, { once: true });
  touch();
  try {
    const response = await doFetch(`${getApiBaseUrl()}/api/v1${path}`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
        Accept: "application/x-ndjson",
        "Accept-Language": currentLocale(),
      },
      body: JSON.stringify(body),
      signal: idle.signal,
    });
    if (!response.ok) {
      return { ok: false, status: response.status, message: await readErrorDetail(response) };
    }
    if (!response.body) {
      return { ok: false, status: null, message: networkErrorMessage() };
    }
    await readNdjson(response.body, options.onEvent, touch, idle.signal);
    if (options.signal?.aborted) return { ok: false, status: null, message: "aborted" };
    if (idle.signal.aborted) return { ok: false, status: null, message: STREAM_TIMEOUT };
    return { ok: true, data: undefined };
  } catch {
    if (options.signal?.aborted) {
      return { ok: false, status: null, message: "aborted" };
    }
    if (idle.signal.aborted) {
      return { ok: false, status: null, message: STREAM_TIMEOUT };
    }
    return { ok: false, status: null, message: networkErrorMessage() };
  } finally {
    clearTimeout(timer);
    options.signal?.removeEventListener("abort", forward);
  }
}

export function streamChat(
  token: string,
  body: ChatRequest,
  options: StreamOptions,
): Promise<ApiResult<void>> {
  return postStream("/agent/chat", token, body, options);
}

export function streamGreeting(
  token: string,
  projectId: string,
  options: StreamOptions,
): Promise<ApiResult<void>> {
  return postStream("/agent/greeting", token, { project_id: projectId }, options);
}
