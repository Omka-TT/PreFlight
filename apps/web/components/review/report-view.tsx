"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import {
  CircleAlert,
  Download,
  GitCompare,
  MessageCircle,
  Share2,
  TriangleAlert,
  VideoOff,
} from "lucide-react";
import { useRef, useState, type RefObject } from "react";

import { CoachPanel } from "@/components/coach/coach-panel";
import type { CoachChatHandle, CoachRequest } from "@/components/coach/coach-chat";
import { CompareView } from "@/components/review/compare-view";
import { ResultsPanel } from "@/components/review/results-panel";
import { ShareDialog } from "@/components/review/share-dialog";
import { EmptyState } from "@/components/empty-state";
import { browserReviewDeps } from "@/components/review/deps";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { downloadMarkers } from "@/lib/api-client";
import type { CriterionReport, ReportResponse, ReviewReport, Version } from "@/lib/api-types";
import { formatMessage, getMessages } from "@/lib/i18n";
import {
  formatTimecode,
  playbackQueryOptions,
  reportQueryOptions,
  timelineMarkers,
} from "@/lib/review-query";
import { getBrowserAccessToken } from "@/lib/supabase/token";
import { cn } from "@/lib/utils";

const messages = getMessages();
const text = messages.review.report;
const dateTimeFormatter = new Intl.DateTimeFormat("ru-RU", {
  dateStyle: "medium",
  timeStyle: "short",
});

const VERDICT_CLASSES: Record<ReviewReport["verdict"], string> = {
  high: "text-success",
  medium: "text-warning",
  low: "text-danger",
};

function scoreTone(score: number): string {
  if (score >= 80) return "bg-success";
  if (score >= 60) return "bg-warning";
  return "bg-danger";
}

export function ReportView({
  projectId,
  reportId,
  videoId,
  versions,
}: {
  projectId: string;
  reportId: string;
  /** Выбранная версия; без неё — последняя. */
  videoId?: string;
  versions: Version[];
}) {
  const report = useQuery(reportQueryOptions(projectId, reportId, browserReviewDeps, videoId));

  if (report.isPending) {
    return (
      <div role="status" aria-label={text.loading} className="space-y-4">
        <Skeleton className="rounded-card h-48" />
        <Skeleton className="rounded-card h-72" />
      </div>
    );
  }
  if (report.isError) {
    return (
      <div role="alert">
        <EmptyState
          icon={CircleAlert}
          title={text.loadError}
          description={report.error.message}
          action={
            <Button disabled={report.isFetching} onClick={() => void report.refetch()}>
              {messages.common.retry}
            </Button>
          }
        />
      </div>
    );
  }
  return <ReportContent projectId={projectId} data={report.data} versions={versions} />;
}

function ReportContent({
  projectId,
  data,
  versions,
}: {
  projectId: string;
  data: ReportResponse;
  versions: Version[];
}) {
  const [compareOpen, setCompareOpen] = useState(false);
  const [shareOpen, setShareOpen] = useState(false);
  const canCompare = versions.filter((item) => item.report_id !== null).length >= 2;
  const videoRef = useRef<HTMLVideoElement>(null);
  const chatRef = useRef<CoachChatHandle>(null);
  const [coachOpen, setCoachOpen] = useState(false);
  const [highlighted, setHighlighted] = useState<string | null>(null);

  async function askCoach(request: CoachRequest) {
    setCoachOpen(true);
    await chatRef.current?.open();
    await chatRef.current?.ask(request);
  }

  async function openCoach(adviceId?: string) {
    setCoachOpen(true);
    // Сначала первое сообщение с планом (если его ещё нет), затем вопрос по совету.
    await chatRef.current?.open();
    if (adviceId) {
      await chatRef.current?.ask({ adviceId });
    }
  }

  function showAdvice(adviceId: string) {
    setHighlighted(adviceId);
    document
      .getElementById(`advice-${adviceId}`)
      ?.scrollIntoView({ behavior: "smooth", block: "center" });
  }
  const report = data.report;
  const markers = timelineMarkers(report.advice, report.main_weakness, data.video_duration_sec);

  function seek(seconds: number) {
    const video = videoRef.current;
    if (!video) return;
    video.currentTime = seconds;
    video.scrollIntoView({ behavior: "smooth", block: "nearest" });
    void video.play().catch(() => undefined);
  }

  return (
    <div className="space-y-6">
      <ScoreCard data={data} />

      <div className="grid gap-6 lg:grid-cols-[minmax(0,320px)_1fr]">
        <div className="space-y-3">
          <Player projectId={projectId} data={data} videoRef={videoRef} />
          <section aria-label={text.timeline}>
            <h2 className="text-muted-foreground text-xs font-medium">{text.timeline}</h2>
            {markers.length === 0 ? (
              <p className="text-muted-foreground mt-2 text-xs">{text.timelineEmpty}</p>
            ) : (
              <div className="bg-muted relative mt-3 h-3 rounded-full">
                {markers.map((marker) => (
                  <button
                    key={marker.id}
                    type="button"
                    title={`${formatTimecode(marker.seconds)} · ${marker.label}`}
                    aria-label={formatMessage(text.seekTo, {
                      time: formatTimecode(marker.seconds),
                    })}
                    onClick={() => seek(marker.seconds)}
                    className={cn(
                      "focus-visible:ring-ring absolute top-1/2 h-4 w-4 -translate-x-1/2 -translate-y-1/2 cursor-pointer rounded-full border-2 border-white focus-visible:ring-2 focus-visible:outline-none dark:border-black",
                      marker.kind === "weakness" ? "bg-danger" : "bg-primary",
                    )}
                    style={{ left: `${marker.percent}%` }}
                  />
                ))}
              </div>
            )}
          </section>
        </div>

        <div className="space-y-6">
          {report.main_weakness ? (
            <section className="rounded-card border-danger/40 bg-card border p-5">
              <h2 className="text-danger flex items-center gap-2 text-sm font-semibold">
                <TriangleAlert className="h-4 w-4" aria-hidden="true" />
                {text.mainWeakness}
              </h2>
              <p className="mt-2 text-sm">{report.main_weakness.text}</p>
              {report.main_weakness.evidence_sec !== null ? (
                <SeekButton seconds={report.main_weakness.evidence_sec} onSeek={seek} />
              ) : null}
            </section>
          ) : null}

          <section className="rounded-card border-border bg-card border p-5">
            <h2 className="font-semibold">{text.advice}</h2>
            {report.advice.length === 0 ? (
              <p className="text-muted-foreground mt-2 text-sm">{text.adviceEmpty}</p>
            ) : (
              <ol className="mt-3 space-y-3">
                {report.advice.map((item) => (
                  <li
                    key={item.id}
                    id={`advice-${item.id}`}
                    className={cn(
                      "border-border rounded-control border-b pb-3 transition-colors last:border-0 last:pb-0",
                      highlighted === item.id ? "bg-primary/10" : "",
                    )}
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-medium">{item.title}</span>
                      <SourceBadge source={item.source} />
                    </div>
                    <p className="mt-1 text-sm">{item.text}</p>
                    <div className="flex flex-wrap items-center gap-x-4">
                      {item.evidence_sec !== null ? (
                        <SeekButton seconds={item.evidence_sec} onSeek={seek} />
                      ) : null}
                      <button
                        type="button"
                        onClick={() => void openCoach(item.id)}
                        className="text-primary mt-1 inline-flex cursor-pointer items-center gap-1 text-xs font-medium underline-offset-2 hover:underline"
                      >
                        <MessageCircle className="h-3.5 w-3.5" aria-hidden="true" />
                        {text.coach}
                      </button>
                    </div>
                  </li>
                ))}
              </ol>
            )}
            <Actions
              projectId={projectId}
              videoId={data.video_id}
              onOpenCoach={() => void openCoach()}
              onShare={() => setShareOpen(true)}
              canCompare={canCompare}
              compareOpen={compareOpen}
              onToggleCompare={() => setCompareOpen((value) => !value)}
            />
          </section>
        </div>
      </div>

      <section>
        <h2 className="font-semibold">{text.subscores}</h2>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {report.subscores.map((item) => (
            <div key={item.key} className="rounded-card border-border bg-card border p-4">
              <p className="text-muted-foreground text-xs">{item.title}</p>
              <p className="mt-1 text-2xl font-semibold">{item.score}</p>
              <ScoreBar score={item.score} />
              {item.note ? <p className="text-muted-foreground mt-2 text-xs">{item.note}</p> : null}
            </div>
          ))}
        </div>
      </section>

      <section>
        <h2 className="font-semibold">{text.criteria}</h2>
        <ul className="mt-3 grid gap-3 md:grid-cols-2">
          {report.criteria.map((item) => (
            <CriterionCard key={item.key} item={item} onSeek={seek} />
          ))}
        </ul>
      </section>

      <div className="grid gap-6 md:grid-cols-2">
        <Facts title={text.observations} items={report.observations} />
        <Facts title={text.measured} items={report.measured} />
      </div>

      {compareOpen && canCompare ? (
        <CompareView
          projectId={projectId}
          versions={versions}
          onAskCoach={() => void askCoach({ quickAction: "compare" })}
        />
      ) : null}

      <ResultsPanel projectId={projectId} videoId={data.video_id} />

      {shareOpen ? (
        <ShareDialog
          projectId={projectId}
          videoId={data.video_id}
          onClose={() => setShareOpen(false)}
        />
      ) : null}

      <CoachPanel
        canCompare={canCompare}
        open={coachOpen}
        projectId={projectId}
        chatRef={chatRef}
        onClose={() => setCoachOpen(false)}
        onSeek={seek}
        onAdvice={showAdvice}
      />
    </div>
  );
}

function ScoreCard({ data }: { data: ReportResponse }) {
  const report = data.report;
  return (
    <section className="rounded-card border-border bg-card border p-5 md:p-6">
      <div className="flex flex-wrap items-end gap-x-6 gap-y-3">
        <div>
          <p className="text-muted-foreground text-xs">{text.scoreLabel}</p>
          <p className="mt-1 flex items-baseline gap-2">
            <span className="text-5xl font-semibold tracking-tight">{report.score}</span>
            <span className="text-muted-foreground text-sm">{text.outOf}</span>
          </p>
        </div>
        <div className="min-w-0 flex-1">
          <p className={cn("text-lg font-semibold", VERDICT_CLASSES[report.verdict])}>
            {report.verdict_title}
          </p>
          {report.verdict_note ? <p className="mt-1 text-sm">{report.verdict_note}</p> : null}
        </div>
      </div>
      {/* Подпись обязательна рядом с каждой оценкой (CLAUDE.md, раздел честности). */}
      <p className="text-muted-foreground mt-4 text-xs">{report.disclaimer}</p>
      {/* Бэкенд присылает готовую фразу «Не откалибровано: …»; своей метки не добавляем. */}
      {!report.calibrated && report.calibration_note ? (
        <p className="text-warning mt-1 text-xs">{report.calibration_note}</p>
      ) : null}
      <p className="text-muted-foreground mt-3 text-xs">
        {formatMessage(text.createdAt, {
          date: dateTimeFormatter.format(new Date(data.created_at)),
        })}
        {data.from_cache ? ` · ${text.fromCache}` : ""}
      </p>
    </section>
  );
}

function Player({
  projectId,
  data,
  videoRef,
}: {
  projectId: string;
  data: ReportResponse;
  videoRef: RefObject<HTMLVideoElement | null>;
}) {
  const playback = useQuery({
    ...playbackQueryOptions(projectId, browserReviewDeps, data.video_id),
    enabled: data.source_available,
  });
  const [broken, setBroken] = useState(false);

  if (!data.source_available || (playback.isError && !playback.data)) {
    return (
      <div className="rounded-card border-border bg-muted text-muted-foreground flex aspect-[9/16] w-full flex-col items-center justify-center gap-2 border p-6 text-center text-sm">
        <VideoOff className="h-6 w-6" aria-hidden="true" />
        {data.source_available ? text.videoError : text.videoGone}
      </div>
    );
  }
  if (!playback.data) {
    return <Skeleton className="rounded-card aspect-[9/16] w-full" />;
  }
  return (
    <div>
      <video
        ref={videoRef}
        src={playback.data.url}
        controls
        playsInline
        preload="metadata"
        aria-label={text.videoLabel}
        onError={() => setBroken(true)}
        className="rounded-card aspect-[9/16] w-full bg-black object-contain"
      />
      {broken ? <p className="text-danger mt-2 text-xs">{text.videoError}</p> : null}
      {data.source_delete_after ? (
        <p className="text-muted-foreground mt-2 text-xs">
          {formatMessage(text.videoDeleteAt, {
            date: dateTimeFormatter.format(new Date(data.source_delete_after)),
          })}
        </p>
      ) : null}
    </div>
  );
}

function Actions({
  projectId,
  videoId,
  onOpenCoach,
  onShare,
  canCompare,
  compareOpen,
  onToggleCompare,
}: {
  projectId: string;
  videoId: string;
  onOpenCoach: () => void;
  onShare: () => void;
  canCompare: boolean;
  compareOpen: boolean;
  onToggleCompare: () => void;
}) {
  const markers = useMutation({
    mutationFn: async () => {
      const token = await getBrowserAccessToken();
      if (!token) {
        throw new Error(messages.home.errors.sessionExpired);
      }
      const result = await downloadMarkers(token, projectId, videoId);
      if (!result.ok) {
        throw new Error(text.markersError);
      }
      const url = URL.createObjectURL(result.data);
      const link = document.createElement("a");
      link.href = url;
      link.download = `preflight-markers-${projectId}.csv`;
      link.click();
      URL.revokeObjectURL(url);
    },
  });

  return (
    <div className="border-border mt-5 flex flex-wrap items-center gap-3 border-t pt-4">
      <Button onClick={onOpenCoach}>
        <MessageCircle className="h-4 w-4" aria-hidden="true" />
        {text.openCoach}
      </Button>
      <Button variant="secondary" disabled={markers.isPending} onClick={() => markers.mutate()}>
        <Download className="h-4 w-4" aria-hidden="true" />
        {text.markers}
      </Button>
      <Button variant="secondary" onClick={onShare}>
        <Share2 className="h-4 w-4" aria-hidden="true" />
        {messages.share.open}
      </Button>
      {canCompare ? (
        <Button variant="secondary" onClick={onToggleCompare}>
          <GitCompare className="h-4 w-4" aria-hidden="true" />
          {compareOpen ? messages.compare.close : messages.compare.open}
        </Button>
      ) : null}
      {markers.isError ? (
        <p role="alert" className="text-danger w-full text-xs">
          {markers.error.message}
        </p>
      ) : null}
    </div>
  );
}

function CriterionCard({
  item,
  onSeek,
}: {
  item: CriterionReport;
  onSeek: (seconds: number) => void;
}) {
  return (
    <li className="rounded-card border-border bg-card border p-4">
      <div className="flex items-center justify-between gap-3">
        <h3 className="text-sm font-semibold">{item.title}</h3>
        <span className="text-lg font-semibold">{item.score}</span>
      </div>
      <ScoreBar score={item.score} />
      <div className="mt-2 flex flex-wrap gap-2">
        <SourceBadge source={item.source} />
        {item.labels.map((label) => (
          <span key={label} className="bg-muted rounded-full px-2 py-0.5 text-xs">
            {label}
          </span>
        ))}
      </div>
      <p className="mt-2 text-sm">{item.reason}</p>
      <p className="text-muted-foreground mt-1 text-xs">
        {formatMessage(text.aiScore, { score: item.ai_score })}
        {item.measured_score !== null
          ? ` · ${formatMessage(text.measuredScore, { score: item.measured_score })}`
          : ""}
      </p>
      {item.evidence_sec !== null ? (
        <SeekButton seconds={item.evidence_sec} onSeek={onSeek} />
      ) : null}
    </li>
  );
}

function ScoreBar({ score }: { score: number }) {
  return (
    <div className="bg-muted mt-2 h-1.5 overflow-hidden rounded-full" aria-hidden="true">
      <div className={cn("h-full rounded-full", scoreTone(score))} style={{ width: `${score}%` }} />
    </div>
  );
}

function SourceBadge({ source }: { source: string }) {
  return (
    <span className="border-border text-muted-foreground rounded-full border px-2 py-0.5 text-xs">
      {source}
    </span>
  );
}

function SeekButton({ seconds, onSeek }: { seconds: number; onSeek: (seconds: number) => void }) {
  const time = formatTimecode(seconds);
  return (
    <button
      type="button"
      onClick={() => onSeek(seconds)}
      className="text-primary mt-1 cursor-pointer text-xs font-medium underline-offset-2 hover:underline"
    >
      {formatMessage(text.seekTo, { time })}
    </button>
  );
}

function Facts({
  title,
  items,
}: {
  title: string;
  items: ReadonlyArray<{ key: string; title: string; value: string; label: string }>;
}) {
  return (
    <section className="rounded-card border-border bg-card border p-5">
      <h2 className="font-semibold">{title}</h2>
      <dl className="mt-3 space-y-2">
        {items.map((item) => (
          <div
            key={item.key}
            className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1"
          >
            <dt className="text-muted-foreground text-sm">{item.title}</dt>
            <dd className="text-right text-sm">
              {item.value} <span className="text-muted-foreground text-xs">· {item.label}</span>
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
