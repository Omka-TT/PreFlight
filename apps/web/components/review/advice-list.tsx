"use client";

import { ChevronDown, Sparkles } from "lucide-react";

import { StaggerItem, StaggerList } from "@/components/motion";
import { TimedText, type Seek } from "@/components/review/time-button";
import { SourceIcon, SourceLegend } from "@/components/ui/source-icon";
import type { AdviceItem, ReviewReport } from "@/lib/api-types";
import { formatMessage, getMessages } from "@/lib/i18n";
import { isMainWeakness, orderedAdvice, sourceKind, VISIBLE_ADVICE } from "@/lib/report";
import { cn } from "@/lib/utils";

const text = getMessages().review.report;

interface AdviceListProps {
  report: ReviewReport;
  highlighted: string | null;
  onSeek: Seek;
  onCoach: (adviceId: string) => void;
}

/** «Что исправить»: три главных совета на виду, остальные — под «Ещё замечания». */
export function AdviceList({ report, highlighted, onSeek, onCoach }: AdviceListProps) {
  const items = orderedAdvice(report);
  const row = (item: AdviceItem, index: number) => (
    <AdviceRow
      key={item.id}
      item={item}
      number={index + 1}
      main={isMainWeakness(item, report.main_weakness)}
      highlighted={highlighted === item.id}
      onSeek={onSeek}
      onCoach={onCoach}
    />
  );
  const rest = items.slice(VISIBLE_ADVICE);
  const present = new Set(items.map((item) => sourceKind(item.source)));
  const kinds = (["measured", "ai", "mixed"] as const).filter((kind) => present.has(kind));

  return (
    <section className="surface surface-glow p-5 md:p-6">
      <h2 className="text-lg font-semibold">{text.advice}</h2>
      {items.length === 0 ? (
        <p className="text-muted-foreground mt-2 text-sm">{text.adviceEmpty}</p>
      ) : (
        <StaggerList as="ol" className="mt-3 space-y-2">
          {items.slice(0, VISIBLE_ADVICE).map(row)}
        </StaggerList>
      )}
      {rest.length > 0 ? (
        <details className="group mt-3">
          <summary className="text-primary focus-visible:ring-ring rounded-control inline-flex cursor-pointer list-none items-center gap-1 text-sm font-medium focus-visible:ring-2 focus-visible:outline-none">
            {formatMessage(text.moreAdvice, { count: rest.length })}
            <ChevronDown
              className="h-4 w-4 transition-transform duration-150 group-open:rotate-180"
              aria-hidden="true"
            />
          </summary>
          <StaggerList as="ol" className="mt-2 space-y-2">
            {rest.map((item, index) => row(item, VISIBLE_ADVICE + index))}
          </StaggerList>
        </details>
      ) : null}
      {kinds.length > 0 ? (
        <div className="mt-4">
          <SourceLegend kinds={kinds} />
        </div>
      ) : null}
    </section>
  );
}

function AdviceRow({
  item,
  number,
  main,
  highlighted,
  onSeek,
  onCoach,
}: {
  item: AdviceItem;
  number: number;
  main: boolean;
  highlighted: boolean;
  onSeek: Seek;
  onCoach: (adviceId: string) => void;
}) {
  return (
    <StaggerItem
      id={`advice-${item.id}`}
      className={cn(
        "rounded-control -mx-2 flex gap-3 p-2 transition-colors duration-200",
        main ? "bg-danger/[0.04] ring-danger/25 ring-1 ring-inset" : "hover:bg-muted",
        highlighted ? "bg-primary-soft" : "",
      )}
    >
      <span
        aria-hidden="true"
        className="bg-primary-soft text-primary flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-sm font-semibold"
      >
        {number}
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex min-h-7 items-start justify-between gap-2">
          <div className="flex min-h-7 flex-wrap items-center gap-x-2 gap-y-1">
            <h3 className="text-sm font-semibold">{item.title}</h3>
            {main ? (
              <span className="bg-danger/8 text-danger rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap">
                {text.mainWeakness}
              </span>
            ) : null}
          </div>
          <SourceIcon source={item.source} className="mt-0.5" />
        </div>
        <p className="mt-1 text-sm leading-relaxed">
          <TimedText text={item.text} seconds={item.evidence_sec} onSeek={onSeek} />
        </p>
        <button
          type="button"
          onClick={() => onCoach(item.id)}
          className="ai-action focus-visible:ring-ring text-foreground mt-2 inline-flex h-10 cursor-pointer items-center gap-1.5 rounded-full px-3 text-xs font-semibold md:h-8 transition-[transform,box-shadow] duration-200 ease-out hover:-translate-y-0.5 focus-visible:ring-2 focus-visible:outline-none"
        >
          <Sparkles className="text-primary h-3.5 w-3.5" aria-hidden="true" />
          {text.coach}
        </button>
      </div>
    </StaggerItem>
  );
}
