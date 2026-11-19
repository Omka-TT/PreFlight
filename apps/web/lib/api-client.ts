/** Клиент бэкенда PreFlight. Не бросает исключений: ошибка возвращается в результате. */
import type {
  ActionResult,
  Conversation,
  CreateProjectRequest,
  Me,
  Playback,
  Project,
  ProjectList,
  ProjectStatus,
  ReportResponse,
  SignUploadRequest,
  SignUploadResponse,
} from "@/lib/api-types";

const DEFAULT_API_URL = "http://localhost:8000";
const API_PREFIX = "/api/v1";
const DEFAULT_TIMEOUT_MS = 15_000;

export const NETWORK_ERROR_MESSAGE = "Не удалось связаться с сервером. Проверь соединение";
export const VALIDATION_ERROR_MESSAGE = "Проверь введённые данные и попробуй ещё раз";

export type ApiResult<T> =
  { ok: true; data: T } | { ok: false; status: number | null; message: string };

export function getApiBaseUrl(): string {
  return process.env.NEXT_PUBLIC_API_URL || DEFAULT_API_URL;
}

interface ApiRequestOptions {
  token: string;
  method?: "GET" | "POST" | "DELETE";
  body?: unknown;
  query?: Record<string, string | number | undefined>;
  timeoutMs?: number;
}

function buildUrl(path: string, query: ApiRequestOptions["query"]): string {
  const url = new URL(`${getApiBaseUrl()}${API_PREFIX}${path}`);
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== undefined && value !== "") {
      url.searchParams.set(key, String(value));
    }
  }
  return url.toString();
}

export async function apiRequest<T>(
  path: string,
  options: ApiRequestOptions,
): Promise<ApiResult<T>> {
  const headers: Record<string, string> = {
    Authorization: `Bearer ${options.token}`,
    Accept: "application/json",
  };
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  try {
    const response = await fetch(buildUrl(path, options.query), {
      method: options.method ?? "GET",
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      cache: "no-store",
      signal: AbortSignal.timeout(options.timeoutMs ?? DEFAULT_TIMEOUT_MS),
    });
    if (!response.ok) {
      return { ok: false, status: response.status, message: await readErrorDetail(response) };
    }
    if (response.status === 204) {
      return { ok: true, data: undefined as T };
    }
    return { ok: true, data: (await response.json()) as T };
  } catch {
    return { ok: false, status: null, message: NETWORK_ERROR_MESSAGE };
  }
}

/** Достаёт понятный текст ошибки из ответа бэкенда ({"detail": "..."}). */
export async function readErrorDetail(response: Response): Promise<string> {
  try {
    const body: unknown = await response.json();
    if (typeof body === "object" && body !== null && "detail" in body) {
      const detail = (body as { detail: unknown }).detail;
      if (typeof detail === "string" && detail) {
        return detail;
      }
      if (Array.isArray(detail)) {
        return VALIDATION_ERROR_MESSAGE;
      }
    }
  } catch {
    // Тело ответа не JSON: вернём код состояния.
  }
  return `Ошибка сервера (HTTP ${response.status})`;
}

export function getMe(token: string): Promise<ApiResult<Me>> {
  return apiRequest<Me>("/me", { token });
}

export function listProjects(
  token: string,
  params: { q?: string; limit?: number } = {},
): Promise<ApiResult<ProjectList>> {
  return apiRequest<ProjectList>("/projects", { token, query: params });
}

export function signUpload(
  token: string,
  body: SignUploadRequest,
): Promise<ApiResult<SignUploadResponse>> {
  return apiRequest<SignUploadResponse>("/uploads/sign", { token, method: "POST", body });
}

export function createProject(
  token: string,
  body: CreateProjectRequest,
): Promise<ApiResult<Project>> {
  return apiRequest<Project>("/projects", { token, method: "POST", body });
}

export function deleteProject(token: string, projectId: string): Promise<ApiResult<void>> {
  return apiRequest<void>(`/projects/${encodeURIComponent(projectId)}`, {
    token,
    method: "DELETE",
  });
}

export function getProject(token: string, projectId: string): Promise<ApiResult<Project>> {
  return apiRequest<Project>(`/projects/${encodeURIComponent(projectId)}`, { token });
}

/** Кнопка «Проверить»: ставит проверку в очередь. Повторный вызов вернёт ту же задачу. */
export function startReview(token: string, projectId: string): Promise<ApiResult<ProjectStatus>> {
  return apiRequest<ProjectStatus>(`/projects/${encodeURIComponent(projectId)}/review`, {
    token,
    method: "POST",
  });
}

export function getProjectStatus(
  token: string,
  projectId: string,
): Promise<ApiResult<ProjectStatus>> {
  return apiRequest<ProjectStatus>(`/projects/${encodeURIComponent(projectId)}/status`, { token });
}

export function getReport(token: string, projectId: string): Promise<ApiResult<ReportResponse>> {
  return apiRequest<ReportResponse>(`/projects/${encodeURIComponent(projectId)}/report`, {
    token,
  });
}

export function getPlayback(token: string, projectId: string): Promise<ApiResult<Playback>> {
  return apiRequest<Playback>(`/projects/${encodeURIComponent(projectId)}/playback`, { token });
}

/** Маркеры CSV. Ссылку нельзя открыть напрямую: нужен заголовок с токеном. */
export async function downloadMarkers(token: string, projectId: string): Promise<ApiResult<Blob>> {
  const path = `/projects/${encodeURIComponent(projectId)}/report/markers.csv`;
  try {
    const response = await fetch(buildUrl(path, undefined), {
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
      signal: AbortSignal.timeout(DEFAULT_TIMEOUT_MS),
    });
    if (!response.ok) {
      return { ok: false, status: response.status, message: await readErrorDetail(response) };
    }
    return { ok: true, data: await response.blob() };
  } catch {
    return { ok: false, status: null, message: NETWORK_ERROR_MESSAGE };
  }
}

export function getConversation(
  token: string,
  projectId: string | null,
): Promise<ApiResult<Conversation>> {
  return apiRequest<Conversation>("/agent/conversation", {
    token,
    query: { project_id: projectId ?? undefined },
  });
}

/** «Новый диалог»: удаляет сообщения диалога (после подтверждения в интерфейсе). */
export function clearConversation(
  token: string,
  projectId: string | null,
): Promise<ApiResult<void>> {
  return apiRequest<void>("/agent/conversation", {
    token,
    method: "DELETE",
    query: { project_id: projectId ?? undefined },
  });
}

export function decideAction(
  token: string,
  actionId: string,
  decision: "confirm" | "decline",
): Promise<ApiResult<ActionResult>> {
  return apiRequest<ActionResult>(`/agent/actions/${encodeURIComponent(actionId)}/${decision}`, {
    token,
    method: "POST",
  });
}
