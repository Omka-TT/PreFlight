"use client";

import { AnimatePresence } from "framer-motion";
import { useMutation, useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import {
  ArrowLeft,
  CircleAlert,
  CircleCheck,
  Circle,
  Film,
  LoaderCircle,
  PlayCircle,
  RotateCw,
  SearchX,
  VideoOff,
} from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { EmptyState } from "@/components/empty-state";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { browserReviewDeps } from "@/components/review/deps";
import { ReportView } from "@/components/review/report-view";
import { PayLink } from "@/components/billing/pay-link";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  useVersionUpload,
  VersionPicker,
  VERSIONS_QUERY_KEY,
  VersionUploadButton,
  VersionUploadStatus,
} from "@/components/review/versions-bar";
import { getProject, listVersions, startReview } from "@/lib/api-client";
import type { Job, ProjectStatus, VersionList } from "@/lib/api-types";
import { formatMessage, getMessages } from "@/lib/i18n";
import { analysisFailure, isAnalysisFailReason } from "@/lib/user-errors";
import { PROJECTS_QUERY_KEY } from "@/lib/projects-query";
import {
  ApiQueryError,
  isJobActive,
  JOB_STEPS,
  PROJECT_STATUS_QUERY_KEY,
  projectStatusQueryOptions,
} from "@/lib/review-query";
import { getBrowserAccessToken } from "@/lib/supabase/token";
import { cn } from "@/lib/utils";

const messages = getMessages();
const text = messages.review;

/** Проект проверки: кнопка «Проверить», экран обработки с опросом раз в 2 с, отчёт. */
export function ProjectView({ projectId }: { projectId: string }) {
  const status = useQuery(projectStatusQueryOptions(projectId, browserReviewDeps));
  const project = useQuery({
    queryKey: [PROJECTS_QUERY_KEY, "one", projectId],
    queryFn: async () => {
      const token = await getBrowserAccessToken();
      if (!token) {
        throw new Error(messages.home.errors.sessionExpired);
      }
      const result = await getProject(token, projectId);
      if (!result.ok) {
        throw new ApiQueryError(result.message, result.status);
      }
      return result.data;
    },
  });

  return (
    <div>
      <Link
        href="/projects"
        className="text-muted-foreground hover:text-foreground inline-flex min-h-10 items-center gap-1 text-sm"
      >
        <ArrowLeft className="h-4 w-4" aria-hidden="true" />
        {text.back}
      </Link>
      <h1 className="mt-3 truncate text-2xl font-semibold tracking-tight">
        {project.data ? project.data.title || messages.home.untitled : " "}
      </h1>
      <div className="mt-6">
        {project.data?.mode === "clipping" ? (
          <EmptyState icon={Film} title={text.start.title} description={text.start.clipping} />
        ) : (
          <ProjectBody projectId={projectId} status={status} />
        )}
      </div>
    </div>
  );
}

function ProjectBody({
  projectId,
  status,
}: {
  projectId: string;
  status: UseQueryResult<ProjectStatus>;
}) {
  const [selectedVideoId, setSelectedVideoId] = useState<string | null>(null);
  // Загрузка версии живёт здесь: отчёт при смене версии пересоздаётся, а загрузка продолжается.
  const upload = useVersionUpload(projectId, () => setSelectedVideoId(null));
  const versions = useQuery({
    // Номер версии и отчёт в ключе: список обновляется после загрузки и проверки.
    queryKey: [
      VERSIONS_QUERY_KEY,
      projectId,
      status.data?.version_number ?? 0,
      status.data?.report_id ?? "none",
    ],
    enabled: status.isSuccess,
    queryFn: async (): Promise<VersionList> => {
      const token = await getBrowserAccessToken();
      if (!token) throw new Error(messages.home.errors.sessionExpired);
      const result = await listVersions(token, projectId);
      if (!result.ok) throw new ApiQueryError(result.message, result.status);
      return result.data;
    },
  });

  if (status.isPending) {
    return (
      <div role="status" aria-label={messages.common.loading} className="space-y-4">
        <Skeleton className="rounded-card h-40" />
        <Skeleton className="rounded-card h-64" />
      </div>
    );
  }

  if (status.isError) {
    const notFound = status.error instanceof ApiQueryError && status.error.status === 404;
    return (
      <div role="alert">
        <EmptyState
          icon={notFound ? SearchX : CircleAlert}
          title={notFound ? text.notFound : text.loadError}
          description={notFound ? "" : status.error.message}
          action={
            notFound ? undefined : (
              <Button disabled={status.isFetching} onClick={() => void status.refetch()}>
                {messages.common.retry}
              </Button>
            )
          }
        />
      </div>
    );
  }

  const data = status.data;
  const job = data.job;

  if (isJobActive(data) && job) {
    return <ProcessingPanel job={job} />;
  }

  const list = versions.data?.items ?? [];
  const selected = selectedVideoId
    ? list.find((item) => item.video_id === selectedVideoId)
    : undefined;
  const reportId = selected ? selected.report_id : data.report_id;

  return (
    <div className="space-y-6">
      <VersionPicker
        versions={list}
        selectedVideoId={selected?.video_id ?? null}
        onSelect={setSelectedVideoId}
      />
      <VersionUploadStatus upload={upload} />
      {selected ? null : (
        <>
          {job?.status === "failed" ? <FailedPanel job={job} /> : null}
          {data.report_id && job?.status !== "failed" ? null : (
            <StartPanel projectId={projectId} status={data} />
          )}
        </>
      )}
      {!reportId && list.length > 1 ? <VersionUploadButton upload={upload} /> : null}
      {reportId ? (
        <ReportView
          key={reportId}
          projectId={projectId}
          reportId={reportId}
          videoId={selected?.video_id}
          versions={list}
          actions={
            <>
              <VersionUploadButton upload={upload} />
              {selected || job?.status === "failed" ? null : (
                <RecheckButton projectId={projectId} status={data} />
              )}
            </>
          }
        />
      ) : null}
    </div>
  );
}

/** Запуск проверки: повтор бесплатный (кеш) — сразу, спишется проверка — через подтверждение. */
function useReviewStart(projectId: string, status: ProjectStatus) {
  const queryClient = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const start = useMutation({
    mutationFn: async () => {
      const token = await getBrowserAccessToken();
      if (!token) {
        throw new Error(messages.home.errors.sessionExpired);
      }
      const result = await startReview(token, projectId);
      if (!result.ok) {
        // 402 — проверок нет: под сообщением кнопка «Оплатить».
        throw new ApiQueryError(result.message, result.status);
      }
      return result.data;
    },
    onSuccess: (next) => {
      // Сразу показываем экран обработки; дальше опрос статуса.
      queryClient.setQueryData([PROJECT_STATUS_QUERY_KEY, projectId], next);
      void queryClient.invalidateQueries({ queryKey: [PROJECTS_QUERY_KEY] });
    },
  });
  const again = Boolean(status.report_id) || status.job?.status === "failed";
  const recheck = again ? status.recheck : null;
  const needsConfirm = recheck !== null && recheck !== undefined && !recheck.free;
  const note = recheck?.free
    ? text.start.recheckFree
    : status.first_check_free
      ? messages.versions.firstCheckFree
      : text.start.minutesNote;
  const dialog =
    confirming && recheck ? (
      <ConfirmDialog
        title={text.start.confirmTitle}
        description={
          recheck.checks_left <= 0
            ? text.start.confirmNotEnough
            : formatMessage(text.start.confirmText, { left: recheck.checks_left - 1 })
        }
        confirmLabel={text.start.confirmButton}
        confirmDisabled={recheck.checks_left <= 0}
        onCancel={() => setConfirming(false)}
        onConfirm={() => {
          setConfirming(false);
          start.mutate();
        }}
      />
    ) : null;
  return {
    again,
    note,
    dialog,
    pending: start.isPending,
    error: start.error,
    run: () => (needsConfirm ? setConfirming(true) : start.mutate()),
  };
}

/** «Проверить ещё раз» в строке действий отчёта. */
function RecheckButton({ projectId, status }: { projectId: string; status: ProjectStatus }) {
  const start = useReviewStart(projectId, status);
  if (!status.source_available || !status.can_start) return null;
  return (
    <>
      <Button
        variant="ghost"
        size="sm"
        className="px-2.5"
        title={start.note}
        disabled={start.pending}
        onClick={start.run}
      >
        {start.pending ? (
          <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
        ) : (
          <RotateCw className="h-4 w-4" aria-hidden="true" />
        )}
        {start.pending ? text.start.starting : text.start.againShort}
      </Button>
      {start.error ? (
        <div role="alert" className="order-last w-full">
          <p className="text-danger text-xs">{start.error.message}</p>
          {start.error instanceof ApiQueryError && start.error.status === 402 ? <PayLink /> : null}
        </div>
      ) : null}
      <AnimatePresence>{start.dialog}</AnimatePresence>
    </>
  );
}

function StartPanel({ projectId, status }: { projectId: string; status: ProjectStatus }) {
  const start = useReviewStart(projectId, status);

  if (!status.source_available) {
    if (status.report_id) {
      return null;
    }
    return <EmptyState icon={VideoOff} title={text.start.title} description={text.sourceGone} />;
  }
  if (!status.can_start) {
    return null;
  }

  const again = start.again;
  // Временный сбой сервиса: кнопка «Повторить» вместо «Проверить ещё раз».
  const overloaded =
    status.job?.status === "failed" &&
    (status.job.reason === "overloaded" ||
      status.job.reason === "ai_unavailable" ||
      status.job.reason === "ai_rate_limited");
  return (
    <section className="surface p-5 md:p-6">
      {again ? null : (
        <>
          <h2 className="text-lg font-semibold">{text.start.title}</h2>
          <p className="text-muted-foreground mt-1 max-w-2xl text-sm">{text.start.description}</p>
        </>
      )}
      <div className={cn("flex flex-wrap items-center gap-3", again ? "" : "mt-5")}>
        <Button
          variant={again ? "secondary" : "primary"}
          disabled={start.pending}
          onClick={start.run}
        >
          {start.pending ? (
            <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
          ) : (
            <PlayCircle className="h-4 w-4" aria-hidden="true" />
          )}
          {start.pending
            ? text.start.starting
            : overloaded
              ? text.failed.retry
              : again
                ? text.start.again
                : text.start.button}
        </Button>
        <p className="text-muted-foreground max-w-md text-xs">{start.note}</p>
      </div>
      <AnimatePresence>{start.dialog}</AnimatePresence>
      {start.error ? (
        <div role="alert" className="mt-3">
          <p className="text-danger text-sm">{start.error.message}</p>
          {start.error instanceof ApiQueryError && start.error.status === 402 ? <PayLink /> : null}
        </div>
      ) : null}
    </section>
  );
}

function ProcessingPanel({ job }: { job: Job }) {
  const current = job.status === "queued" ? -1 : JOB_STEPS.indexOf(job.step);
  return (
    <section className="surface p-5 md:p-6" aria-live="polite" aria-busy="true">
      <div className="flex items-center gap-2">
        <LoaderCircle className="text-primary h-5 w-5 animate-spin" aria-hidden="true" />
        <h2 className="text-lg font-semibold">{text.processing.title}</h2>
        {job.attempt > 1 ? (
          <span className="text-muted-foreground text-xs">
            · {formatMessage(text.processing.attempt, { attempt: job.attempt })}
          </span>
        ) : null}
      </div>
      {job.status === "queued" ? (
        <p className="text-muted-foreground mt-2 text-sm">{text.processing.queued}</p>
      ) : null}
      {job.eta_sec !== null && job.eta_sec !== undefined ? (
        <p className="text-muted-foreground mt-2 text-sm tabular-nums">{etaText(job.eta_sec)}</p>
      ) : null}

      <div
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={job.progress}
        aria-label={text.processing.title}
        className="bg-muted mt-4 h-2 overflow-hidden rounded-full"
      >
        <div
          className="bg-primary relative h-full overflow-hidden rounded-full transition-[width] duration-500"
          style={{ width: `${Math.max(job.progress, 3)}%` }}
        >
          <span
            aria-hidden="true"
            className="animate-scan absolute inset-y-0 left-0 w-1/3 bg-linear-to-r from-transparent via-[var(--shine)] to-transparent"
          />
        </div>
      </div>

      <ol className="mt-5 grid gap-2 sm:grid-cols-2">
        {JOB_STEPS.map((step, index) => {
          const done = index < current;
          const active = index === current;
          const Icon = done ? CircleCheck : active ? LoaderCircle : Circle;
          return (
            <li
              key={step}
              className={cn(
                "flex items-center gap-2 text-sm",
                done
                  ? "text-foreground"
                  : active
                    ? "text-foreground font-medium"
                    : "text-muted-foreground",
              )}
            >
              <Icon
                className={cn(
                  "h-4 w-4 shrink-0",
                  done ? "text-success" : active ? "text-primary animate-spin" : "",
                )}
                aria-hidden="true"
              />
              {text.processing.steps[step]}
            </li>
          );
        })}
      </ol>
      <p className="text-muted-foreground mt-5 text-xs">{text.processing.leaveNote}</p>
    </section>
  );
}

/**
 * Оценка по замерам прошлых проверок, округлённо: до 45 с — секунды шагом 10,
 * до полутора минут — «около минуты», дальше — целые минуты.
 */
export function etaText(seconds: number): string {
  if (seconds <= 0) {
    return text.processing.etaAlmost;
  }
  if (seconds <= 45) {
    return formatMessage(text.processing.etaSeconds, {
      seconds: Math.max(10, Math.round(seconds / 10) * 10),
    });
  }
  if (seconds < 90) {
    return text.processing.etaMinute;
  }
  return formatMessage(text.processing.etaMinutes, { minutes: Math.round(seconds / 60) });
}

function FailedPanel({ job }: { job: Job }) {
  // Сбой ИИ-анализа — заголовок и текст по причине из словаря, без технических деталей.
  const analysis = isAnalysisFailReason(job.reason) ? analysisFailure(job.reason) : null;
  return (
    <section
      role="alert"
      className="rounded-card border-danger/40 bg-card flex items-start gap-3 border p-5"
    >
      <CircleAlert className="text-danger mt-0.5 h-5 w-5 shrink-0" aria-hidden="true" />
      <div>
        <h2 className="font-semibold">
          {analysis
            ? analysis.title
            : job.reason === "overloaded"
              ? text.failed.overloaded
              : job.reason === "paywall"
                ? text.start.paywallTitle
                : text.failed.title}
        </h2>
        <p className="mt-1 text-sm">{analysis ? analysis.text : job.error}</p>
        {job.reason === "paywall" ? <PayLink /> : null}
        {job.retryable ? null : (
          <p className="text-muted-foreground mt-1 text-sm">
            {text.failed.notRetryable}{" "}
            <Link href="/home" className="text-primary underline-offset-2 hover:underline">
              {messages.nav.home}
            </Link>
          </p>
        )}
      </div>
    </section>
  );
}
