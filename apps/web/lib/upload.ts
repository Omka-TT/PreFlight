/** Проверки и загрузка видео из браузера. */

import { getMessages } from "@/lib/i18n";

/** Тексты ошибок загрузки — на языке сайта (их показывает, например, оплата с чеком). */
const errors = () => getMessages().home.errors;

export interface FileInfo {
  name: string;
  size: number;
  type: string;
}

export interface FileLimits {
  maxFileMb: number;
  allowedContentTypes: readonly string[];
}

export type FileCheck = { ok: true } | { ok: false; reason: "type" | "size" | "empty" };

const BYTES_IN_MB = 1024 * 1024;
const ALLOWED_EXTENSIONS = [".mp4", ".mov"];
const YOUTUBE_HOSTS = new Set(["youtube.com", "www.youtube.com", "m.youtube.com"]);
const YOUTUBE_PATH_PREFIXES = ["/shorts/", "/live/", "/embed/"];

/** Проверяет файл до отправки, чтобы сразу показать понятную ошибку. Бэкенд проверяет повторно. */
export function checkVideoFile(file: FileInfo, limits: FileLimits): FileCheck {
  const name = file.name.toLowerCase();
  const hasAllowedExtension = ALLOWED_EXTENSIONS.some((extension) => name.endsWith(extension));
  if (!hasAllowedExtension || !limits.allowedContentTypes.includes(file.type)) {
    return { ok: false, reason: "type" };
  }
  if (file.size <= 0) {
    return { ok: false, reason: "empty" };
  }
  if (file.size > limits.maxFileMb * BYTES_IN_MB) {
    return { ok: false, reason: "size" };
  }
  return { ok: true };
}

/** Размер файла в мегабайтах с округлением вверх. */
export function fileSizeMb(sizeBytes: number): number {
  return Math.ceil(sizeBytes / BYTES_IN_MB);
}

/** Похожа ли строка на ссылку на видео YouTube (те же правила, что на бэкенде). */
export function isYoutubeUrl(value: string): boolean {
  let url: URL;
  try {
    url = new URL(value.trim());
  } catch {
    return false;
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") {
    return false;
  }
  const host = url.hostname.toLowerCase();
  if (host === "youtu.be") {
    return url.pathname.length > 1;
  }
  if (!YOUTUBE_HOSTS.has(host)) {
    return false;
  }
  if (url.pathname === "/watch") {
    return Boolean(url.searchParams.get("v"));
  }
  return YOUTUBE_PATH_PREFIXES.some(
    (prefix) => url.pathname.startsWith(prefix) && url.pathname.length > prefix.length,
  );
}

/**
 * Разбирает тайм-код «мм:сс» или «чч:мм:сс» в секунды.
 * Пустая строка даёт null, некорректная — undefined.
 */
export function parseTimecode(value: string): number | null | undefined {
  const trimmed = value.trim();
  if (trimmed === "") {
    return null;
  }
  if (!/^\d{1,3}(:[0-5]?\d){1,2}$/.test(trimmed)) {
    return undefined;
  }
  return trimmed.split(":").reduce((total, part) => total * 60 + Number(part), 0);
}

export class UploadError extends Error {
  constructor(
    message: string,
    readonly status: number | null,
  ) {
    super(message);
    this.name = "UploadError";
  }
}

interface UploadOptions {
  onProgress?: (percent: number) => void;
  signal?: AbortSignal;
  /** Сколько ждать продвижения загрузки; по умолчанию UPLOAD_STALL_MS. */
  stallMs?: number;
}

/**
 * Загрузка «встала»: ни одного байта за 60 с (сеть пропала, телефон уснул) — запрос
 * прерывается с понятной ошибкой и кнопкой «Повторить» вместо застывшей полосы. Общего
 * предела нет: большой файл на медленной сети грузится сколько нужно, пока идёт.
 */
export const UPLOAD_STALL_MS = 60_000;

/**
 * Загружает файл по подписанной ссылке хранилища (PUT). XMLHttpRequest вместо fetch,
 * потому что только он сообщает прогресс отправки.
 */
export function uploadFileToSignedUrl(
  uploadUrl: string,
  file: File,
  { onProgress, signal, stallMs = UPLOAD_STALL_MS }: UploadOptions = {},
): Promise<void> {
  return new Promise((resolve, reject) => {
    let stalled: ReturnType<typeof setTimeout> | undefined;
    let timedOut = false;
    const watch = () => {
      clearTimeout(stalled);
      stalled = setTimeout(() => {
        timedOut = true;
        request.abort();
      }, stallMs);
    };
    if (signal?.aborted) {
      reject(new DOMException(errors().uploadCancelled, "AbortError"));
      return;
    }
    const request = new XMLHttpRequest();
    request.open("PUT", uploadUrl);
    request.setRequestHeader("content-type", file.type);
    request.setRequestHeader("x-upsert", "false");

    request.upload.onprogress = (event) => {
      watch();
      if (event.lengthComputable && onProgress) {
        onProgress(Math.round((event.loaded / event.total) * 100));
      }
    };
    request.onloadend = () => clearTimeout(stalled);
    request.onload = () => {
      if (request.status >= 200 && request.status < 300) {
        resolve();
      } else {
        reject(new UploadError(errors().uploadFailed, request.status));
      }
    };
    request.onerror = () => reject(new UploadError(errors().uploadFailed, null));
    request.ontimeout = () => reject(new UploadError(errors().uploadFailed, null));
    request.onabort = () =>
      reject(
        timedOut
          ? new UploadError(errors().uploadFailed, null)
          : new DOMException(errors().uploadCancelled, "AbortError"),
      );
    signal?.addEventListener("abort", () => request.abort(), { once: true });

    watch();
    request.send(file);
  });
}
