"use client";

import { AnimatePresence } from "framer-motion";
import { useQuery } from "@tanstack/react-query";
import { CircleAlert, CircleHelp } from "lucide-react";
import { useRef, useState, type ReactNode } from "react";

import type { CoachChatHandle, CoachRequest } from "@/components/coach/coach-chat";
import { UpsellBanner } from "@/components/billing/upsell-banner";
import { CoachPanel } from "@/components/coach/coach-panel";
import { EmptyState } from "@/components/empty-state";
import { Reveal } from "@/components/motion";
import { AdviceList } from "@/components/review/advice-list";
import { CompareView } from "@/components/review/compare-view";
import { CriteriaList } from "@/components/review/criteria-list";
import { browserReviewDeps } from "@/components/review/deps";
import { Player } from "@/components/review/player";
import { ReportActions } from "@/components/review/report-actions";
import { ReportDetails } from "@/components/review/report-details";
import { ResultsPanel } from "@/components/review/results-panel";
import { ScoreRing, VERDICT_TEXT } from "@/components/review/score-ring";
import { ShareDialog } from "@/components/review/share-dialog";
import type { Seek } from "@/components/review/time-button";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import type { ReportResponse, Version } from "@/lib/api-types";
import { formatMessage, getMessages } from "@/lib/i18n";
import { scrollBehavior, staggerStyle } from "@/lib/motion";
import { isMainWeakness } from "@/lib/report";
import { reportQueryOptions } from "@/lib/review-query";
import { cn } from "@/lib/utils";

const messages = getMessages();
const text = messages.review.report;

interface ReportViewProps {
  projectId: string;
  reportId: string;
  /** Выбранная версия; без неё — последняя. */
  videoId?: string;
  versions: Version[];
  /** Действия проекта в общей строке (исправленная версия, повторная проверка). */
  actions?: ReactNode;
}

export function ReportView({ projectId, reportId, videoId, versions, actions }: ReportViewProps) {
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
  return (
    <ReportContent projectId={projectId} data={report.data} versions={versions} actions={actions} />
  );
}

function ReportContent({
  projectId,
  data,
  versions,
  actions,
}: {
  projectId: string;
  data: ReportResponse;
  versions: Version[];
  actions?: ReactNode;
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
    const row = document.getElementById(`advice-${adviceId}`);
    // Совет может лежать под закрытым «Ещё замечания».
    const hidden = row?.closest("details");
    if (hidden) hidden.open = true;
    row?.scrollIntoView({ behavior: scrollBehavior(), block: "center" });
  }

  function seek(seconds: number) {
    const video = videoRef.current;
    if (!video) return;
    video.currentTime = seconds;
    video.scrollIntoView({ behavior: scrollBehavior(), block: "nearest" });
    void video.play().catch(() => undefined);
  }
  const onSeek: Seek = data.source_available ? seek : undefined;
  const report = data.report;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-6">
        <div className="animate-rise-in stagger" style={staggerStyle(0)}>
          <ScoreCard data={data} />
        </div>

        <UpsellBanner />

        {/* На телефоне действия ниже отчёта: сначала балл и советы. */}
        <div
          className="animate-rise-in stagger space-y-4 max-md:order-last"
          style={staggerStyle(1)}
        >
          <ReportActions
            projectId={projectId}
            videoId={data.video_id}
            canCompare={canCompare}
            compareOpen={compareOpen}
            onOpenCoach={() => void openCoach()}
            onShare={() => setShareOpen(true)}
            onToggleCompare={() => setCompareOpen((value) => !value)}
          >
            {actions}
          </ReportActions>
          {compareOpen && canCompare ? (
            <CompareView
              projectId={projectId}
              versions={versions}
              onAskCoach={() => void askCoach({ quickAction: "compare" })}
            />
          ) : null}
        </div>

        {/* Видео удалено — без пустой правой колонки. */}
        <Reveal
          className={cn(
            "grid items-start gap-6",
            data.source_available && "lg:grid-cols-[minmax(0,1fr)_280px] lg:grid-rows-[auto_1fr]",
          )}
        >
          <AdviceList
            report={report}
            highlighted={highlighted}
            onSeek={onSeek}
            onCoach={(adviceId) => void openCoach(adviceId)}
          />
          <div
            className={cn(
              data.source_available &&
                "lg:sticky lg:top-20 lg:col-start-2 lg:row-span-2 lg:row-start-1",
            )}
          >
            <Player projectId={projectId} data={data} videoRef={videoRef} onSeek={onSeek} />
          </div>
          <CriteriaList criteria={report.criteria} onSeek={onSeek} />
        </Reveal>

        <Reveal>
          <ReportDetails data={data} />
        </Reveal>
      </div>

      <Reveal>
        <ResultsPanel projectId={projectId} videoId={data.video_id} />
      </Reveal>

      <AnimatePresence>
        {shareOpen ? (
          <ShareDialog
            projectId={projectId}
            videoId={data.video_id}
            onClose={() => setShareOpen(false)}
          />
        ) : null}
      </AnimatePresence>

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

/** «Ограничено слабым критерием» и по нажатию — готовое пояснение бэкенда. */
function VerdictLimit({ note }: { note: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="mt-0.5">
      <button
        type="button"
        aria-expanded={open}
        aria-label={`${text.verdictLimited}. ${text.verdictLimitedMore}`}
        onClick={() => setOpen((value) => !value)}
        className="text-muted-foreground hover:text-foreground focus-visible:ring-ring inline-flex cursor-pointer items-center gap-1 rounded text-sm focus-visible:ring-2 focus-visible:outline-none"
      >
        {text.verdictLimited}
        <CircleHelp className="h-4 w-4" aria-hidden="true" />
      </button>
      {open ? <p className="animate-rise-in mt-1 text-sm">{note}</p> : null}
    </div>
  );
}

function ScoreCard({ data }: { data: ReportResponse }) {
  const report = data.report;
  return (
    <section className="surface surface-glow grid grid-cols-[auto_minmax(0,1fr)] items-center gap-x-5 gap-y-4 p-5 sm:gap-y-1 md:p-6">
      <div className="sm:row-span-2">
        <ScoreRing score={report.score} verdict={report.verdict} reportId={data.id} />
      </div>
      <div className="sm:self-end">
        <p className={cn("text-xl font-semibold", VERDICT_TEXT[report.verdict])}>
          {report.verdict_title}
        </p>
        {report.verdict_note ? <VerdictLimit note={report.verdict_note} /> : null}
      </div>
      <div className="max-sm:col-span-2 sm:self-start">
        {/* Главная слабость отмечена у своего совета; строкой — только если такого совета нет. */}
        {report.main_weakness &&
        !report.advice.some((item) => isMainWeakness(item, report.main_weakness)) ? (
          <p className="leading-relaxed">
            {formatMessage(text.mainWeaknessLine, {
              criterion: report.main_weakness.criterion_title,
              score: report.main_weakness.score,
            })}
          </p>
        ) : null}
        {/* Подписи обязательны рядом с каждой оценкой (CLAUDE.md, раздел честности): тихим
            серым, но всегда на виду. Бэкенд присылает готовую фразу «Не откалибровано: …». */}
        <p className="text-muted-foreground mt-3 text-xs">
          {report.disclaimer}
          {!report.calibrated && report.calibration_note ? `. ${report.calibration_note}` : ""}
        </p>
        {data.from_cache ? (
          <p className="text-muted-foreground mt-1 text-xs">{text.fromCache}</p>
        ) : null}
      </div>
    </section>
  );
}
