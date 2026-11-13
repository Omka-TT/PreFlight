/** Клиент бэкенда PreFlight. Типы ответов пока описаны вручную; с этапа 2 генерируются из OpenAPI. */

const DEFAULT_API_URL = "http://localhost:8000";
const API_PREFIX = "/api/v1";
const DEFAULT_TIMEOUT_MS = 8000;

export type PlanName = "free" | "starter" | "pro";

export interface Me {
  id: string;
  email: string | null;
  plan: PlanName;
  onboarding_completed: boolean;
  usage: {
    period: string;
    minutes_used: number;
    minutes_limit: number;
  };
}

export type ApiResult<T> =
  { ok: true; data: T } | { ok: false; status: number | null; message: string };

export function getApiBaseUrl(): string {
  return process.env.NEXT_PUBLIC_API_URL || DEFAULT_API_URL;
}

interface ApiFetchOptions {
  token: string;
  timeoutMs?: number;
}

/** GET-запрос к API с токеном пользователя. Не бросает исключений: ошибка возвращается в результате. */
export async function apiGet<T>(path: string, options: ApiFetchOptions): Promise<ApiResult<T>> {
  try {
    const response = await fetch(`${getApiBaseUrl()}${API_PREFIX}${path}`, {
      headers: { Authorization: `Bearer ${options.token}`, Accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(options.timeoutMs ?? DEFAULT_TIMEOUT_MS),
    });
    if (!response.ok) {
      return { ok: false, status: response.status, message: await readErrorDetail(response) };
    }
    return { ok: true, data: (await response.json()) as T };
  } catch (error) {
    return {
      ok: false,
      status: null,
      message: error instanceof Error ? error.message : "Неизвестная ошибка сети",
    };
  }
}

async function readErrorDetail(response: Response): Promise<string> {
  try {
    const body: unknown = await response.json();
    if (typeof body === "object" && body !== null && "detail" in body) {
      const detail = (body as { detail: unknown }).detail;
      if (typeof detail === "string") {
        return detail;
      }
    }
  } catch {
    // Тело ответа не JSON: вернём код состояния.
  }
  return `HTTP ${response.status}`;
}

export function getMe(token: string): Promise<ApiResult<Me>> {
  return apiGet<Me>("/me", { token });
}
