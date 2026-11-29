"use client";

import { useState } from "react";

import type { ReviewReport } from "@/lib/api-types";
import { getMessages } from "@/lib/i18n";
import { firstShowOfReport } from "@/lib/motion";
import { useCountUp } from "@/lib/use-count-up";
import { cn } from "@/lib/utils";

const text = getMessages().review.report;

const SIZE = 120;
const STROKE = 10;
const RADIUS = (SIZE - STROKE) / 2;
const LENGTH = 2 * Math.PI * RADIUS;

export const VERDICT_TEXT: Record<ReviewReport["verdict"], string> = {
  high: "text-success",
  medium: "text-warning",
  low: "text-danger",
};

/**
 * Балл в круге. Цвет — по вердикту, чтобы круг и слова рядом не спорили. Круг заполняется
 * каждый раз (650 мс), число считается от нуля только при первом показе отчёта.
 */
export function ScoreRing({
  score,
  verdict,
  reportId,
}: {
  score: number;
  verdict: ReviewReport["verdict"];
  reportId?: string;
}) {
  const [first] = useState(
    () => reportId !== undefined && typeof window !== "undefined" && firstShowOfReport(reportId),
  );
  const shown = useCountUp(score, first);
  return (
    <div className="relative h-30 w-30 shrink-0">
      <svg viewBox={`0 0 ${SIZE} ${SIZE}`} className="h-full w-full -rotate-90" aria-hidden="true">
        <circle
          cx={SIZE / 2}
          cy={SIZE / 2}
          r={RADIUS}
          fill="none"
          strokeWidth={STROKE}
          className="stroke-muted"
        />
        <circle
          cx={SIZE / 2}
          cy={SIZE / 2}
          r={RADIUS}
          fill="none"
          strokeWidth={STROKE}
          strokeLinecap="round"
          strokeDasharray={LENGTH}
          strokeDashoffset={LENGTH * (1 - Math.min(Math.max(score, 0), 100) / 100)}
          className={cn(
            "animate-ring-fill stroke-current [filter:drop-shadow(0_0_6px_currentColor)_drop-shadow(0_0_14px_currentColor)]",
            VERDICT_TEXT[verdict],
          )}
        />
      </svg>
      <p className="absolute inset-0 flex flex-col items-center justify-center">
        <span className="sr-only">{text.scoreLabel}: </span>
        <span className="text-5xl leading-none font-bold tracking-tight tabular-nums">{shown}</span>
        <span className="text-muted-foreground mt-1 text-xs"> {text.outOf}</span>
      </p>
    </div>
  );
}
