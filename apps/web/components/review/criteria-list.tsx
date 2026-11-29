import { ChevronDown } from "lucide-react";

import { StaggerItem, StaggerList } from "@/components/motion";
import { TimedText, type Seek } from "@/components/review/time-button";
import { SourceIcon, SourceLegend } from "@/components/ui/source-icon";
import type { CriterionReport } from "@/lib/api-types";
import { getMessages } from "@/lib/i18n";
import { sourceKind } from "@/lib/report";
import { cn } from "@/lib/utils";

const text = getMessages().review.report;

/** Цвет шкалы по баллу — плавный градиент слева направо и лёгкое свечение. */
export function scoreTone(score: number): string {
  if (score >= 80)
    return "bg-linear-to-r from-success/50 to-success shadow-[0_0_10px_-2px_var(--success)]";
  if (score >= 60)
    return "bg-linear-to-r from-warning/50 to-warning shadow-[0_0_10px_-2px_var(--warning)]";
  return "bg-linear-to-r from-danger/50 to-danger shadow-[0_0_10px_-2px_var(--danger)]";
}

/** Критерии строками: название, полоска, балл; обоснование — по нажатию. */
export function CriteriaList({
  criteria,
  onSeek,
}: {
  criteria: readonly CriterionReport[];
  onSeek: Seek;
}) {
  const present = new Set(criteria.map((item) => sourceKind(item.source)));
  const kinds = (["measured", "ai", "mixed"] as const).filter((kind) => present.has(kind));
  return (
    <section className="surface surface-glow p-5 md:p-6">
      <h2 className="text-lg font-semibold">{text.criteria}</h2>
      <StaggerList className="mt-2 space-y-1">
        {criteria.map((item) => (
          <StaggerItem key={item.key} className="flex items-start gap-1">
            <details className="group min-w-0 flex-1">
              <summary className="rounded-control focus-visible:ring-ring hover:bg-muted -ml-2 flex min-h-11 cursor-pointer list-none items-center gap-3 px-2 transition-colors duration-150 focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-inset">
                <span className="min-w-0 flex-1 text-sm font-medium sm:w-40 sm:flex-none">
                  {item.title}
                </span>
                <span
                  aria-hidden="true"
                  className="bg-muted h-1.5 w-16 shrink-0 overflow-hidden rounded-full sm:w-auto sm:flex-1"
                >
                  <span
                    className={cn(
                      "animate-bar-fill block h-full origin-left rounded-full",
                      scoreTone(item.score),
                    )}
                    style={{ width: `${item.score}%` }}
                  />
                </span>
                <span className="w-8 text-right text-sm font-semibold tabular-nums">
                  {item.score}
                </span>
                <ChevronDown
                  className="text-muted-foreground h-4 w-4 shrink-0 transition-transform duration-150 group-open:rotate-180"
                  aria-hidden="true"
                />
              </summary>
              <div className="animate-rise-in pt-1 pb-3 text-sm leading-relaxed">
                <p>
                  <TimedText text={item.reason} seconds={item.evidence_sec} onSeek={onSeek} />
                </p>
                {/* Подписи, которых нет в самом источнике («оценка» у темпа), не теряются. */}
                {extraLabels(item).length > 0 ? (
                  <p className="text-muted-foreground mt-1 text-xs">
                    {extraLabels(item).join(" · ")}
                  </p>
                ) : null}
              </div>
            </details>
            <SourceIcon source={item.source} className="mt-2.5 w-10 justify-end" />
          </StaggerItem>
        ))}
      </StaggerList>
      <div className="mt-3">
        <SourceLegend kinds={kinds} />
      </div>
    </section>
  );
}

/** «оценка» — измерение приблизительное; остальные подписи повторяют источник. */
function extraLabels(item: CriterionReport): string[] {
  const own = new Set(item.source.split(" + "));
  return item.labels
    .filter((label) => !own.has(label))
    .map((label) => (sourceKind(label) === "estimate" ? text.sources.estimate : label));
}
