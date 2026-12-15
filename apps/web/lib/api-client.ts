/** Клиент бэкенда PreFlight. Не бросает исключений: ошибка возвращается в результате. */
import type {
  Accuracy,
  ActionResult,
  Compare,
  Billing,
  CreatedShare,
  DeleteDataResponse,
  DisplayName,
  BrandProfile,
  CalendarPost,
  CalendarPostInput,
  CalendarPostPatch,
  CalendarResponse,
  BrandProfileInput,
  Upsell,
  UpsellAction,
  PublicReport,
  ResultIn,
  ResultItem,
  ResultList,
  ShareList,
  VersionList,
  Conversation,
  CreateProjectRequest,
  Me,
  OnboardingRequest,
  Payment,
  Playback,
  Project,
  ProjectList,
  ProjectStatus,
  ReportResponse,
  SignUploadRequest,
  SignUploadResponse,
} from "@/lib/api-types";
import { currentLocale, formatMessage, getMessages, type Locale } from "@/lib/i18n";

const DEFAULT_API_URL = "http://localhost:8000";
const API_PREFIX = "/api/v1";
const DEFAULT_TIMEOUT_MS = 15_000;

// Строки — на языке пользователя в момент обращения (ленивый словарь).
const common = getMessages().common;
export const networkErrorMessage = (): string => common.networkError;
const validationErrorMessage = (): string => common.validationError;

export type ApiResult<T> =
  { ok: true; data: T } | { ok: false; status: number | null; message: string };

export function getApiBaseUrl(): string {
  return process.env.NEXT_PUBLIC_API_URL || DEFAULT_API_URL;
}

interface ApiRequestOptions {
  /** null — публичный запрос без входа (страница отчёта по ссылке). */
  token: string | null;
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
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
    Accept: "application/json",
    "Accept-Language": currentLocale(),
  };
  if (options.token) {
    headers.Authorization = `Bearer ${options.token}`;
  }
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  try {
    // Без cache: "no-store": с ним Chromium шлёт OPTIONS перед каждым запросом. Ответы и так
    // не кешируются: сервер отдаёт Cache-Control: no-store.
    const response = await fetch(buildUrl(path, options.query), {
      method: options.method ?? "GET",
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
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
    return { ok: false, status: null, message: networkErrorMessage() };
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
        return validationErrorMessage();
      }
    }
  } catch {
    // Тело ответа не JSON: вернём код состояния.
  }
  return formatMessage(getMessages().common.serverError, { status: response.status });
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

export function getReport(
  token: string,
  projectId: string,
  videoId?: string,
): Promise<ApiResult<ReportResponse>> {
  return apiRequest<ReportResponse>(`/projects/${encodeURIComponent(projectId)}/report`, {
    token,
    query: { video_id: videoId },
  });
}

export function getPlayback(
  token: string,
  projectId: string,
  videoId?: string,
): Promise<ApiResult<Playback>> {
  return apiRequest<Playback>(`/projects/${encodeURIComponent(projectId)}/playback`, {
    token,
    query: { video_id: videoId },
  });
}

/** Маркеры CSV. Ссылку нельзя открыть напрямую: нужен заголовок с токеном. */
export async function downloadMarkers(
  token: string,
  projectId: string,
  videoId?: string,
): Promise<ApiResult<Blob>> {
  const path = `/projects/${encodeURIComponent(projectId)}/report/markers.csv`;
  try {
    const response = await fetch(buildUrl(path, { video_id: videoId }), {
      headers: { Authorization: `Bearer ${token}`, "Accept-Language": currentLocale() },
      signal: AbortSignal.timeout(DEFAULT_TIMEOUT_MS),
    });
    if (!response.ok) {
      return { ok: false, status: response.status, message: await readErrorDetail(response) };
    }
    return { ok: true, data: await response.blob() };
  } catch {
    return { ok: false, status: null, message: networkErrorMessage() };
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

const projectPath = (projectId: string) => `/projects/${encodeURIComponent(projectId)}`;

export function listVersions(token: string, projectId: string): Promise<ApiResult<VersionList>> {
  return apiRequest<VersionList>(`${projectPath(projectId)}/versions`, { token });
}

export function createVersion(
  token: string,
  projectId: string,
  body: { upload_id: string; filename: string; declared_sha256?: string | null },
): Promise<ApiResult<VersionList>> {
  return apiRequest<VersionList>(`${projectPath(projectId)}/versions`, {
    token,
    method: "POST",
    body,
  });
}

export function getCompare(
  token: string,
  projectId: string,
  before?: string,
  after?: string,
): Promise<ApiResult<Compare>> {
  return apiRequest<Compare>(`${projectPath(projectId)}/compare`, {
    token,
    query: { before, after },
  });
}

export function listResults(token: string, projectId: string): Promise<ApiResult<ResultList>> {
  return apiRequest<ResultList>(`${projectPath(projectId)}/results`, { token });
}

export function saveResult(
  token: string,
  projectId: string,
  body: ResultIn,
): Promise<ApiResult<ResultItem>> {
  return apiRequest<ResultItem>(`${projectPath(projectId)}/results`, {
    token,
    method: "PUT",
    body,
  });
}

export function deleteResult(
  token: string,
  projectId: string,
  resultId: string,
): Promise<ApiResult<void>> {
  return apiRequest<void>(`${projectPath(projectId)}/results/${encodeURIComponent(resultId)}`, {
    token,
    method: "DELETE",
  });
}

export function getAccuracy(token: string): Promise<ApiResult<Accuracy>> {
  return apiRequest<Accuracy>("/me/accuracy", { token });
}

export function listShares(token: string, projectId: string): Promise<ApiResult<ShareList>> {
  return apiRequest<ShareList>(`${projectPath(projectId)}/shares`, { token });
}

export function createShare(
  token: string,
  projectId: string,
  body: { days: 1 | 7 | 30; video_id?: string },
): Promise<ApiResult<CreatedShare>> {
  return apiRequest<CreatedShare>(`${projectPath(projectId)}/shares`, {
    token,
    method: "POST",
    body,
  });
}

export function revokeShare(
  token: string,
  projectId: string,
  shareId: string,
): Promise<ApiResult<void>> {
  return apiRequest<void>(`${projectPath(projectId)}/shares/${encodeURIComponent(shareId)}`, {
    token,
    method: "DELETE",
  });
}

/** Публичный отчёт по ссылке: без токена. */
export function getPublicReport(token: string): Promise<ApiResult<PublicReport>> {
  return apiRequest<PublicReport>(`/public/reports/${encodeURIComponent(token)}`, {
    token: null,
  });
}

export function publicMarkersUrl(token: string): string {
  return buildUrl(`/public/reports/${encodeURIComponent(token)}/markers.csv`, undefined);
}

/** Галочка согласия при регистрации по почте. */
export function acceptConsent(token: string): Promise<ApiResult<void>> {
  return apiRequest<void>("/me/consent", { token, method: "POST", body: { accept_terms: true } });
}

export function completeOnboarding(
  token: string,
  body: OnboardingRequest,
): Promise<ApiResult<void>> {
  return apiRequest<void>("/me/onboarding", { token, method: "POST", body });
}

/** «Удалить все мои данные» (по желанию — и аккаунт). Повтор безопасен. */
export function deleteMyData(
  token: string,
  deleteAccount: boolean,
): Promise<ApiResult<DeleteDataResponse>> {
  return apiRequest<DeleteDataResponse>("/me/delete-data", {
    token,
    method: "POST",
    body: { confirm: "delete", delete_account: deleteAccount },
    timeoutMs: 60_000,
  });
}

/** «Тариф»: предложение, текущий доступ и платёж на проверке. */
export function getBilling(token: string): Promise<ApiResult<Billing>> {
  return apiRequest<Billing>("/billing", { token });
}

/** Платёж «на проверке» с кодом (повтор вернёт тот же). */
/** Платёж по выбранному тарифу: цену и лимиты берёт сервер из plans.yaml, не из запроса. */
/**
 * Платёж по выбранному тарифу. replaces — платёж «на проверке», который клиент видел при
 * выборе (null — никакого): сервер заменяет только его, опоздавший запрос получает 409.
 */
export function openPayment(
  token: string,
  offer: "creator" | "pro",
  replaces: string | null,
): Promise<ApiResult<Payment>> {
  return apiRequest<Payment>("/payments", { token, method: "POST", body: { offer, replaces } });
}

export function getPayment(token: string, paymentId: string): Promise<ApiResult<Payment>> {
  return apiRequest<Payment>(`/payments/${encodeURIComponent(paymentId)}`, { token });
}

export function requestReceiptUpload(
  token: string,
  paymentId: string,
  contentType: string,
  sizeBytes: number,
): Promise<ApiResult<{ upload_url: string }>> {
  return apiRequest<{ upload_url: string }>(`/payments/${encodeURIComponent(paymentId)}/receipt`, {
    token,
    method: "POST",
    body: { content_type: contentType, size_bytes: sizeBytes },
  });
}

/** «Я оплатил»: сообщение админу в Telegram. */
/** «Я оплатил»; resend — явная повторная отправка, когда доставка прошлой неизвестна. */
export function submitPayment(
  token: string,
  paymentId: string,
  options: { resend?: boolean } = {},
): Promise<ApiResult<Payment>> {
  return apiRequest<Payment>(`/payments/${encodeURIComponent(paymentId)}/submit`, {
    token,
    method: "POST",
    body: { resend: options.resend ?? false },
    timeoutMs: 45_000,
  });
}

/** Следующая подсказка о тарифе (или null). */
export function getUpsell(token: string): Promise<ApiResult<{ upsell?: Upsell | null }>> {
  return apiRequest<{ upsell?: Upsell | null }>("/me/upsell", { token });
}

export function markUpsell(
  token: string,
  id: string,
  action: UpsellAction,
): Promise<ApiResult<void>> {
  return apiRequest<void>(`/me/upsell/${encodeURIComponent(id)}`, {
    token,
    method: "POST",
    body: { action },
  });
}

/** Как обращаться к пользователю; null — стереть (показывается почта). */
export function updateDisplayName(
  token: string,
  name: string | null,
): Promise<ApiResult<DisplayName>> {
  return apiRequest<DisplayName>("/me/name", {
    token,
    method: "PUT",
    body: { display_name: name },
  });
}

/** Язык интерфейса, разборов и тренера — в профиль (на других устройствах тот же). */
export function updateLocale(token: string, locale: Locale): Promise<ApiResult<void>> {
  return apiRequest<void>("/me/locale", { token, method: "PUT", body: { locale } });
}

/** Профиль канала («Бренд»): свой, по токену. */
export function getBrand(token: string): Promise<ApiResult<BrandProfile>> {
  return apiRequest<BrandProfile>("/me/brand", { token });
}

export function updateBrand(
  token: string,
  body: BrandProfileInput,
): Promise<ApiResult<BrandProfile>> {
  return apiRequest<BrandProfile>("/me/brand", { token, method: "PUT", body });
}

/** Контент-план за период (даты ГГГГ-ММ-ДД, до 62 дней). */
export function getCalendar(
  token: string,
  range: { from: string; to: string },
): Promise<ApiResult<CalendarResponse>> {
  return apiRequest<CalendarResponse>("/calendar", { token, query: range });
}

export function createCalendarPost(
  token: string,
  body: CalendarPostInput,
): Promise<ApiResult<CalendarPost>> {
  return apiRequest<CalendarPost>("/calendar", { token, method: "POST", body });
}

export function updateCalendarPost(
  token: string,
  id: string,
  body: CalendarPostPatch,
): Promise<ApiResult<CalendarPost>> {
  return apiRequest<CalendarPost>(`/calendar/${id}`, { token, method: "PATCH", body });
}

export function deleteCalendarPost(token: string, id: string): Promise<ApiResult<void>> {
  return apiRequest<void>(`/calendar/${id}`, { token, method: "DELETE" });
}
