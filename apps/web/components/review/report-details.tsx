import { dateFormat } from "@/lib/format";
import { ChevronDown } from "lucide-react";

import { scoreTone } from "@/components/review/criteria-list";
import { SourceIcon, SourceLegend } from "@/components/ui/source-icon";
import type { ReportResponse } from "@/lib/api-types";
import { formatMessage, getMessages } from "@/lib/i18n";
import { formatReportValue, sourceKind } from "@/lib/report";
import { cn } from "@/lib/utils";

const text = getMessages().review.report;

const dateTimeFormatter = dateFormat({
  dateStyle: "medium",
  timeStyle: "short",
});

/** «Подробнее»: составляющие, измерения, наблюдения и расчёт балла. Закрыто по умолчанию. */
export function ReportDetails({ data }: { data: ReportResponse }) {
  const report = data.report;
  const present = new Set(
    [...report.measured, ...report.observations].map((item) => sourceKind(item.label)),
  );
  const kinds = (["measured", "estimate", "ai"] as const).filter((kind) => present.has(kind));
  return (
    <details className="surface surface-glow group">
      <summary className="rounded-card focus-visible:ring-ring flex cursor-pointer list-none items-center justify-between gap-3 p-5 focus-visible:ring-2 focus-visible:outline-none md:px-6">
        <span>
          <span className="block text-lg font-semibold">{text.more}</span>
          <span className="text-muted-foreground block text-sm">{text.moreHint}</span>
        </span>
        <ChevronDown
          className="text-muted-foreground h-5 w-5 shrink-0 transition-transform duration-150 group-open:rotate-180"
          aria-hidden="true"
        />
      </summary>
      <div className="animate-rise-in space-y-6 px-5 pb-5 md:px-6 md:pb-6">
        <section>
          <h3 className="text-sm font-semibold">{text.subscores}</h3>
          <div className="mt-3 grid gap-x-6 gap-y-4 sm:grid-cols-2 lg:grid-cols-4">
            {report.subscores.map((item) => (
              <div key={item.key}>
                <div className="flex items-baseline justify-between gap-2">
                  <p className="text-muted-foreground text-sm">{item.title}</p>
                  <p className="font-semibold tabular-nums">{item.score}</p>
                </div>
                <div
                  className="bg-muted mt-1.5 h-1.5 overflow-hidden rounded-full"
                  aria-hidden="true"
                >
                  <div
                    className={cn(
                      "animate-bar-fill h-full origin-left rounded-full",
                      scoreTone(item.score),
                    )}
                    style={{ width: `${item.score}%` }}
                  />
                </div>
                {item.note ? (
                  <p className="text-muted-foreground mt-1 text-xs">{item.note}</p>
                ) : null}
              </div>
            ))}
          </div>
        </section>
        <div className="grid gap-6 md:grid-cols-2">
          <Facts title={text.measured} items={report.measured} />
          <Facts title={text.observations} items={report.observations} />
        </div>
        <SourceLegend kinds={kinds} />
        <section>
          <h3 className="text-sm font-semibold">{text.scoreMath}</h3>
          {report.verdict_note ? <p className="mt-2 text-sm">{report.verdict_note}</p> : null}
          <dl className="mt-2 grid gap-x-6 gap-y-1.5 text-sm md:grid-cols-2">
            {report.criteria.map((item) => (
              <div key={item.key} className="flex flex-wrap justify-between gap-x-4">
                <dt className="text-muted-foreground">{item.title}</dt>
                <dd className="tabular-nums">
                  {formatMessage(text.aiScore, { score: item.ai_score })}
                  {item.measured_score !== null
                    ? ` · ${formatMessage(text.measuredScore, { score: item.measured_score })}`
                    : ""}
                </dd>
              </div>
            ))}
          </dl>
        </section>
        <p className="text-muted-foreground text-xs">
          {formatMessage(text.createdAt, {
            date: dateTimeFormatter.format(new Date(data.created_at)),
          })}
        </p>
      </div>
    </details>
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
    <section>
      <h3 className="text-sm font-semibold">{title}</h3>
      <dl className="mt-2 space-y-1">
        {items.map((item) => (
          <div key={item.key} className="flex items-center gap-2 text-sm">
            <dt className="text-muted-foreground min-w-0 flex-1">{item.title}</dt>
            <dd className="flex max-w-[65%] items-center gap-1 text-right">
              {formatReportValue(item.value)}
              <SourceIcon source={item.label} />
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
