"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, CircleCheck, CloudUpload, LoaderCircle } from "lucide-react";
import { useRouter } from "next/navigation";
import { useId, useRef, useState, type DragEvent, type FormEvent } from "react";

import { PayLink } from "@/components/billing/pay-link";
import { useUserId } from "@/components/shell/user-context";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { createProject, signUpload } from "@/lib/api-client";
import type { ProjectOptions, UploadMode } from "@/lib/api-types";
import { formatMessage, getMessages } from "@/lib/i18n";
import { meQueryOptions } from "@/lib/me-query";
import { browserMeDeps } from "@/lib/me-query.browser";
import { PROJECTS_QUERY_KEY } from "@/lib/projects-query";
import { getBrowserAccessToken } from "@/lib/supabase/token";
import {
  checkVideoFile,
  fileSizeMb,
  isYoutubeUrl,
  parseTimecode,
  UploadError,
  uploadFileToSignedUrl,
} from "@/lib/upload";
import { cn } from "@/lib/utils";

type Language = NonNullable<ProjectOptions["language"]>;
type ClipLength = NonNullable<ProjectOptions["clip_length"]>;

const LANGUAGES: readonly Language[] = [
  "auto",
  "ru",
  "en",
  "es",
  "de",
  "fr",
  "it",
  "pt",
  "tr",
  "uk",
  "kk",
];
const CLIP_LENGTHS: readonly ClipLength[] = ["auto", "lt30", "30_60", "60_90"];

type Phase =
  | { kind: "idle" }
  | { kind: "uploading"; fileName: string; percent: number }
  | { kind: "registering" }
  | { kind: "done"; message: string }
  | { kind: "error"; message: string; retryFile: File | null; needsPayment?: boolean };

const messages = getMessages();

/** Главный блок Home: режим, ссылка YouTube, загрузка файла и опции запуска. */
export function Uploader() {
  const userId = useUserId();
  const queryClient = useQueryClient();
  const router = useRouter();
  const me = useQuery(meQueryOptions(userId, browserMeDeps));
  const fieldId = useId();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  const [mode, setMode] = useState<UploadMode>("review");
  const [phase, setPhase] = useState<Phase>({ kind: "idle" });
  const [dragActive, setDragActive] = useState(false);
  const [link, setLink] = useState("");
  const [rightsConfirmed, setRightsConfirmed] = useState(false);
  const [language, setLanguage] = useState<Language>("auto");
  const [clipLength, setClipLength] = useState<ClipLength>("auto");
  const [topicHint, setTopicHint] = useState("");
  const [rangeStart, setRangeStart] = useState("");
  const [rangeEnd, setRangeEnd] = useState("");

  const limits = me.data?.upload_limits;
  const maxFileMb = limits
    ? mode === "review"
      ? limits.review_max_file_mb
      : limits.clipping_max_file_mb
    : null;
  const busy = phase.kind === "uploading" || phase.kind === "registering";
  const isClipping = mode === "clipping";

  function fail(message: string, retryFile: File | null = null, needsPayment = false) {
    setPhase({ kind: "error", message, retryFile, needsPayment });
  }

  /** Собирает опции запуска; null означает ошибку в диапазоне тайм-кодов. */
  function buildOptions(): ProjectOptions | null {
    // Сгенерированный тип требует оба поля; для проверки готового видео длина клипов не важна.
    const options: ProjectOptions = { language, clip_length: isClipping ? clipLength : "auto" };
    if (!isClipping) {
      return options;
    }
    const start = parseTimecode(rangeStart);
    const end = parseTimecode(rangeEnd);
    if (start === undefined || end === undefined) {
      return null;
    }
    if (end !== null && end <= (start ?? 0)) {
      return null;
    }
    if (topicHint.trim()) {
      options.topic_hint = topicHint.trim();
    }
    if (start !== null) {
      options.range_start_sec = start;
    }
    if (end !== null) {
      options.range_end_sec = end;
    }
    return options;
  }

  async function refreshProjects() {
    await queryClient.invalidateQueries({ queryKey: [PROJECTS_QUERY_KEY] });
  }

  async function startUpload(file: File) {
    const options = buildOptions();
    if (options === null) {
      fail(messages.home.errors.rangeInvalid);
      return;
    }
    if (limits && maxFileMb !== null) {
      const check = checkVideoFile(file, {
        maxFileMb,
        allowedContentTypes: limits.allowed_content_types,
      });
      // Бесплатный лимит файла меньше платного: подсказка и кнопка «Оплатить».
      const paidMb = limits.paid_max_file_mb ?? 0;
      if (
        !check.ok &&
        check.reason === "size" &&
        mode === "review" &&
        paidMb > maxFileMb &&
        file.size <= paidMb * 1024 * 1024
      ) {
        fail(
          formatMessage(messages.home.errors.fileTooLargeFree, {
            size: fileSizeMb(file.size),
            limit: maxFileMb,
            paid: paidMb,
          }),
          null,
          true,
        );
        return;
      }
      if (!check.ok) {
        const text =
          check.reason === "type"
            ? messages.home.errors.fileType
            : check.reason === "empty"
              ? messages.home.errors.fileEmpty
              : formatMessage(messages.home.errors.fileTooLarge, {
                  size: fileSizeMb(file.size),
                  limit: maxFileMb,
                });
        fail(text);
        return;
      }
    }

    const controller = new AbortController();
    abortRef.current = controller;
    setPhase({ kind: "uploading", fileName: file.name, percent: 0 });

    const token = await getBrowserAccessToken();
    if (!token) {
      fail(messages.home.errors.sessionExpired);
      return;
    }
    const signed = await signUpload(token, {
      mode,
      filename: file.name,
      size_bytes: file.size,
      content_type: file.type,
    });
    if (!signed.ok) {
      // 402 — проверки закончились: под сообщением кнопка «Оплатить».
      fail(signed.message, signed.status === null ? file : null, signed.status === 402);
      return;
    }

    try {
      await uploadFileToSignedUrl(signed.data.upload_url, file, {
        signal: controller.signal,
        onProgress: (percent) => setPhase({ kind: "uploading", fileName: file.name, percent }),
      });
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") {
        fail(messages.home.errors.uploadCancelled, file);
      } else if (error instanceof UploadError && error.status !== null) {
        fail(
          maxFileMb === null
            ? messages.home.errors.uploadFailed
            : formatMessage(messages.home.errors.uploadRejected, { limit: maxFileMb }),
        );
      } else {
        fail(messages.home.errors.uploadFailed, file);
      }
      return;
    }

    setPhase({ kind: "registering" });
    const created = await createProject(token, {
      mode,
      options,
      source: { type: "upload", upload_id: signed.data.upload_id, filename: file.name },
    });
    if (!created.ok) {
      fail(created.message);
      return;
    }
    setPhase({
      kind: "done",
      message: formatMessage(messages.home.done, { title: created.data.title }),
    });
    await refreshProjects();
    if (mode === "review") {
      // Проверка запускается на странице проекта кнопкой «Проверить».
      router.push(`/projects/${created.data.id}`);
    }
  }

  async function submitLink(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!isYoutubeUrl(link)) {
      fail(messages.home.errors.linkInvalid);
      return;
    }
    if (!rightsConfirmed) {
      fail(messages.home.errors.rightsRequired);
      return;
    }
    const options = buildOptions();
    if (options === null) {
      fail(messages.home.errors.rangeInvalid);
      return;
    }

    setPhase({ kind: "registering" });
    const token = await getBrowserAccessToken();
    if (!token) {
      fail(messages.home.errors.sessionExpired);
      return;
    }
    const created = await createProject(token, {
      mode: "clipping",
      options,
      source: { type: "youtube", url: link.trim(), rights_confirmed: true },
    });
    if (!created.ok) {
      fail(created.message);
      return;
    }
    setLink("");
    setRightsConfirmed(false);
    setPhase({
      kind: "done",
      message: formatMessage(messages.home.doneLink, {
        title: created.data.title || messages.home.untitled,
      }),
    });
    await refreshProjects();
  }

  function handleFiles(files: FileList | null) {
    const file = files?.[0];
    if (file && !busy) {
      void startUpload(file);
    }
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragActive(false);
    handleFiles(event.dataTransfer.files);
  }

  return (
    <section className="surface animate-rise-in p-5 md:p-8">
      <h1 className="text-2xl font-semibold tracking-tight">{messages.home.title}</h1>

      <div
        role="radiogroup"
        aria-label={messages.home.modeLabel}
        className="bg-muted rounded-control mt-5 inline-flex flex-wrap gap-1 p-1"
      >
        {(["review", "clipping"] as const).map((value) => (
          <button
            key={value}
            type="button"
            role="radio"
            aria-checked={mode === value}
            disabled={busy}
            onClick={() => setMode(value)}
            className={cn(
              "focus-visible:ring-ring h-10 cursor-pointer rounded-[10px] px-4 text-sm font-medium md:h-9 transition duration-200 focus-visible:ring-2 focus-visible:outline-none disabled:cursor-not-allowed",
              mode === value
                ? "bg-card text-foreground shadow-[0_0_0_1px_var(--glow-ring),0_6px_20px_-6px_var(--glow-ai)]"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            {value === "review" ? messages.home.modeReview : messages.home.modeClipping}
          </button>
        ))}
      </div>
      <p className="text-muted-foreground mt-3 text-sm">
        {isClipping ? messages.home.modeClippingHint : messages.home.modeReviewHint}
      </p>

      {isClipping ? (
        <form onSubmit={submitLink} noValidate className="mt-6">
          <div className="flex flex-col gap-3 sm:flex-row">
            <Input
              type="url"
              inputMode="url"
              value={link}
              disabled={busy}
              onChange={(event) => setLink(event.target.value)}
              aria-label={messages.home.linkLabel}
              placeholder={messages.home.linkPlaceholder}
              className="h-12 flex-1"
            />
            <Button type="submit" disabled={busy || link.trim() === ""} className="h-12">
              {messages.home.linkSubmit}
            </Button>
          </div>
          <label className="mt-3 flex cursor-pointer items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={rightsConfirmed}
              disabled={busy}
              onChange={(event) => setRightsConfirmed(event.target.checked)}
              className="accent-primary h-4 w-4"
            />
            {messages.home.rightsLabel}
          </label>
        </form>
      ) : null}

      <div
        onDragOver={(event) => {
          event.preventDefault();
          if (!busy) {
            setDragActive(true);
          }
        }}
        onDragLeave={() => setDragActive(false)}
        onDrop={handleDrop}
        className={cn(
          "group/drop rounded-card mt-6 flex flex-col items-center justify-center border-2 border-dashed px-6 py-10 text-center transition-[border-color,background-color] duration-200",
          dragActive
            ? "dash-border bg-primary-soft border-transparent shadow-[0_0_40px_-8px_var(--glow-ai)]"
            : "border-border hover:border-primary/50 hover:bg-primary-soft/40 hover:shadow-[0_0_36px_-12px_var(--glow-ai)]",
        )}
      >
        {/* Значок в синем круге со свечением: приподнимается при наведении, «дышит» при
            перетаскивании. */}
        <div
          className="cta flex h-16 w-16 items-center justify-center rounded-full shadow-[0_0_0_8px_var(--primary-soft),0_12px_32px_-8px_var(--glow-ai)] transition-transform duration-300 ease-out group-hover/drop:-translate-y-1 group-hover/drop:scale-105"
          data-drag={dragActive || undefined}
        >
          <CloudUpload
            className={cn("h-7 w-7", dragActive && "animate-breathe")}
            aria-hidden="true"
          />
        </div>
        <p className="mt-5 text-base font-semibold">
          {isClipping ? messages.home.dropTitleAlt : messages.home.dropTitle}
        </p>
        <p className="text-muted-foreground mt-1 text-xs">
          {maxFileMb === null
            ? messages.home.dropHintUnknown
            : formatMessage(messages.home.dropHint, { limit: maxFileMb })}
        </p>
        <input
          ref={fileInputRef}
          id={`${fieldId}-file`}
          type="file"
          accept="video/mp4,video/quicktime,.mp4,.mov"
          className="sr-only"
          tabIndex={-1}
          disabled={busy}
          onChange={(event) => {
            handleFiles(event.target.files);
            event.target.value = "";
          }}
        />
        <Button className="mt-5" disabled={busy} onClick={() => fileInputRef.current?.click()}>
          {messages.home.dropButton}
        </Button>
      </div>

      <details className="mt-4">
        <summary className="text-muted-foreground hover:text-foreground focus-visible:ring-ring flex min-h-10 cursor-pointer items-center rounded-md text-sm font-medium focus-visible:ring-2 focus-visible:outline-none">
          {messages.home.optionsTitle}
        </summary>
        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          <div className="flex flex-col gap-1.5">
            <label htmlFor={`${fieldId}-language`} className="text-sm font-medium">
              {messages.home.language}
            </label>
            <Select
              id={`${fieldId}-language`}
              value={language}
              disabled={busy}
              onChange={(event) => {
                const next = LANGUAGES.find((item) => item === event.target.value);
                if (next) {
                  setLanguage(next);
                }
              }}
            >
              {LANGUAGES.map((item) => (
                <option key={item} value={item}>
                  {messages.home.languages[item]}
                </option>
              ))}
            </Select>
          </div>

          {isClipping ? (
            <>
              <div className="flex flex-col gap-1.5">
                <label htmlFor={`${fieldId}-length`} className="text-sm font-medium">
                  {messages.home.clipLength}
                </label>
                <Select
                  id={`${fieldId}-length`}
                  value={clipLength}
                  disabled={busy}
                  onChange={(event) => {
                    const next = CLIP_LENGTHS.find((item) => item === event.target.value);
                    if (next) {
                      setClipLength(next);
                    }
                  }}
                >
                  {CLIP_LENGTHS.map((item) => (
                    <option key={item} value={item}>
                      {messages.home.clipLengths[item]}
                    </option>
                  ))}
                </Select>
              </div>
              <div className="flex flex-col gap-1.5 sm:col-span-2">
                <label htmlFor={`${fieldId}-topic`} className="text-sm font-medium">
                  {messages.home.topicHint}
                </label>
                <Input
                  id={`${fieldId}-topic`}
                  value={topicHint}
                  maxLength={200}
                  disabled={busy}
                  onChange={(event) => setTopicHint(event.target.value)}
                  placeholder={messages.home.topicHintPlaceholder}
                />
              </div>
              <div className="flex flex-col gap-1.5">
                <label htmlFor={`${fieldId}-start`} className="text-sm font-medium">
                  {messages.home.rangeStart}
                </label>
                <Input
                  id={`${fieldId}-start`}
                  value={rangeStart}
                  inputMode="numeric"
                  disabled={busy}
                  onChange={(event) => setRangeStart(event.target.value)}
                  placeholder={messages.home.rangePlaceholder}
                />
              </div>
              <div className="flex flex-col gap-1.5">
                <label htmlFor={`${fieldId}-end`} className="text-sm font-medium">
                  {messages.home.rangeEnd}
                </label>
                <Input
                  id={`${fieldId}-end`}
                  value={rangeEnd}
                  inputMode="numeric"
                  disabled={busy}
                  onChange={(event) => setRangeEnd(event.target.value)}
                  placeholder={messages.home.rangePlaceholder}
                />
              </div>
            </>
          ) : null}
        </div>
      </details>

      <UploadStatus
        phase={phase}
        onCancel={() => abortRef.current?.abort()}
        onRetry={(file) => void startUpload(file)}
      />
    </section>
  );
}

function UploadStatus({
  phase,
  onCancel,
  onRetry,
}: {
  phase: Phase;
  onCancel: () => void;
  onRetry: (file: File) => void;
}) {
  if (phase.kind === "idle") {
    return null;
  }

  if (phase.kind === "uploading") {
    return (
      <div role="status" className="rounded-control border-border mt-6 border p-4">
        <div className="flex items-center justify-between gap-3">
          <p className="min-w-0 truncate text-sm">
            {formatMessage(messages.home.uploading, {
              name: phase.fileName,
              percent: phase.percent,
            })}
          </p>
          <Button variant="ghost" size="sm" onClick={onCancel}>
            {messages.common.cancel}
          </Button>
        </div>
        <div
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={phase.percent}
          className="bg-muted mt-3 h-1.5 overflow-hidden rounded-full"
        >
          <div
            className="bg-primary h-full rounded-full transition-[width] duration-200"
            style={{ width: `${phase.percent}%` }}
          />
        </div>
      </div>
    );
  }

  if (phase.kind === "registering") {
    return (
      <p role="status" className="text-muted-foreground mt-6 flex items-center gap-2 text-sm">
        <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
        {messages.home.registering}
      </p>
    );
  }

  if (phase.kind === "done") {
    return (
      <p role="status" className="text-success mt-6 flex items-start gap-2 text-sm">
        <CircleCheck className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        {phase.message}
      </p>
    );
  }

  const { retryFile } = phase;
  return (
    <div role="alert" className="mt-6 flex flex-wrap items-center gap-3">
      <p className="text-danger flex items-start gap-2 text-sm">
        <CircleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        {phase.message}
      </p>
      {retryFile ? (
        <Button variant="secondary" size="sm" onClick={() => onRetry(retryFile)}>
          {messages.common.retry}
        </Button>
      ) : null}
      {phase.needsPayment ? <PayLink /> : null}
    </div>
  );
}
