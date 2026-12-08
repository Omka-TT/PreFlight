"use client";

import { dateFormat } from "@/lib/format";
import { useQuery } from "@tanstack/react-query";
import { CircleAlert, Download, VideoOff } from "lucide-react";

import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { getPublicReport, publicMarkersUrl } from "@/lib/api-client";
import type { PublicReport as PublicReportData } from "@/lib/api-types";
import { formatMessage, getMessages } from "@/lib/i18n";
import { ApiQueryError, formatTimecode } from "@/lib/review-query";

const messages = getMessages();
const text = messages.publicReport;
const reportText = messages.review.report;
const dateFormatter = dateFormat({ dateStyle: "medium" });

/** Отчёт по публичной ссылке: только чтение, без видео, тренера и расходов. */
export function PublicReport({ token }: { token: string }) {
  const report = useQuery({
    queryKey: ["public-report", token],
    queryFn: async (): Promise<PublicReportData> => {
      const result = await getPublicReport(token);
      if (!result.ok) throw new ApiQueryError(result.message, result.status);
      return result.data;
    },
    retry: (count, error) => !(error instanceof ApiQueryError && error.status === 404) && count < 2,
    staleTime: Infinity,
  });

  if (report.isPending) {
    return <Skeleton className="rounded-card h-96" />;
  }
  if (report.isError) {
    const gone = report.error instanceof ApiQueryError && report.error.status === 404;
    return (
      <EmptyState
        icon={CircleAlert}
        title={gone ? text.notFound : text.loadError}
        description={gone ? "" : report.error.message}
        action={
          gone ? null : (
            <Button
              variant="secondary"
              loading={report.isFetching}
              onClick={() => void report.refetch()}
            >
              {getMessages().common.retry}
            </Button>
          )
        }
      />
    );
  }
  const data = report.data;
  const body = data.report;
  return (
    <article className="space-y-6">
      <header>
        <p className="text-primary text-xs font-medium">{text.badge}</p>
        <h1 className="mt-1 text-2xl font-semibold tracking-tight">{data.title}</h1>
        <p className="text-muted-foreground mt-1 text-sm">
          {formatMessage(text.version, {
            number: data.version_number,
            date: dateFormatter.format(new Date(data.checked_at)),
          })}
          {" · "}
          {formatMessage(text.expires, { date: dateFormatter.format(new Date(data.expires_at)) })}
        </p>
      </header>
      <section className="surface p-5">
        <p className="text-muted-foreground text-xs">{reportText.scoreLabel}</p>
        <p className="mt-1 flex items-baseline gap-2">
          <span className="text-5xl font-semibold">{body.score}</span>
          <span className="text-muted-foreground text-sm">{reportText.outOf}</span>
          <span className="ml-3 text-lg font-semibold">{body.verdict_title}</span>
        </p>
        <p className="text-muted-foreground mt-3 text-xs">{body.disclaimer}</p>
        {!body.calibrated && body.calibration_note ? (
          <p className="text-muted-foreground mt-1 text-xs">{body.calibration_note}</p>
        ) : null}
      </section>
      {body.main_weakness ? (
        <section className="rounded-card border-danger/40 bg-card border p-5">
          <h2 className="text-danger text-sm font-semibold">{reportText.mainWeakness}</h2>
          <p className="mt-2 text-sm">{body.main_weakness.text}</p>
        </section>
      ) : null}
      <section className="surface p-5">
        <h2 className="font-semibold">{reportText.advice}</h2>
        {body.advice.length === 0 ? (
          <p className="text-muted-foreground mt-2 text-sm">{reportText.adviceEmpty}</p>
        ) : (
          <ol className="mt-3 space-y-3">
            {body.advice.map((item) => (
              <li key={item.id} className="text-sm">
                <span className="font-medium">{item.title}</span>{" "}
                <span className="text-muted-foreground text-xs">· {item.source}</span>
                {item.evidence_sec !== null ? (
                  <span className="text-muted-foreground text-xs">
                    {" "}
                    · {formatTimecode(item.evidence_sec)}
                  </span>
                ) : null}
                <p className="mt-1">{item.text}</p>
              </li>
            ))}
          </ol>
        )}
        {data.markers_available ? (
          <a
            href={publicMarkersUrl(token)}
            className="text-primary mt-4 inline-flex items-center gap-1 text-sm underline-offset-2 hover:underline"
          >
            <Download className="h-4 w-4" aria-hidden="true" />
            {text.markers}
          </a>
        ) : null}
      </section>
      <section>
        <h2 className="font-semibold">{reportText.criteria}</h2>
        <ul className="mt-3 grid gap-3 md:grid-cols-2">
          {body.criteria.map((item) => (
            <li key={item.key} className="surface p-4 text-sm">
              <div className="flex items-center justify-between">
                <span className="font-semibold">{item.title}</span>
                <span className="text-lg font-semibold">{item.score}</span>
              </div>
              <p className="text-muted-foreground mt-1 text-xs">{item.source}</p>
              <p className="mt-2">{item.reason}</p>
            </li>
          ))}
        </ul>
      </section>
      <p className="text-muted-foreground flex items-center gap-2 text-xs">
        <VideoOff className="h-4 w-4" aria-hidden="true" />
        {text.noVideo}
      </p>
    </article>
  );
}
