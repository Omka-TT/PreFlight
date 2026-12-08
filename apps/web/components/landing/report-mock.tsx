"use client";

import { Play } from "lucide-react";
import { useState } from "react";

import { DemoPlayer } from "@/components/landing/demo-player";
import { ScoreRing } from "@/components/review/score-ring";
import { getMessages } from "@/lib/i18n";
import { formatTimecode } from "@/lib/review-query";
import { cn } from "@/lib/utils";

const messages = getMessages();
const text = messages.landing.mock;
const SCORE = 84;

/**
 * Макет отчёта на первом экране: плеер с отметками замечаний, балл и правки по таймкодам.
 * Нажатие на таймкод переводит «плеер» к секунде — так же, как в настоящем отчёте.
 */
export function ReportMock() {
  const [active, setActive] = useState(0);

  return (
    <figure className="surface relative mx-auto w-full max-w-4xl overflow-hidden p-3 text-left sm:p-4">
      <figcaption className="text-muted-foreground mb-3 flex items-center justify-between gap-3 px-1 text-xs">
        <span className="bg-primary-soft text-primary rounded-full px-2.5 py-1 font-semibold tracking-wide uppercase">
          {text.label}
        </span>
        <span className="truncate">{text.fileName}</span>
      </figcaption>

      <div className="grid gap-4 md:grid-cols-[minmax(0,14rem)_minmax(0,1fr)]">
        {/* Плеер: свой ролик из public/videos или сцена, которая меняется с таймкодом. */}
        <div className="mx-auto w-full max-w-40 sm:max-w-56">
          <DemoPlayer active={active} />
        </div>

        <div className="flex min-w-0 flex-col gap-4">
          <div className="flex items-center gap-4">
            <ScoreRing score={SCORE} verdict="high" />
            <div className="min-w-0">
              <p className="text-muted-foreground text-xs">{text.score}</p>
              <p className="text-success text-lg font-semibold">{text.verdict}</p>
              <p className="text-muted-foreground mt-1 text-xs">{messages.score.disclaimer}</p>
            </div>
          </div>

          <ul className="grid grid-cols-2 gap-x-4 gap-y-2">
            {text.criteria.map((item) => (
              <li key={item.title} className="text-xs">
                <div className="flex justify-between">
                  <span className="text-muted-foreground">{item.title}</span>
                  <span className="font-medium tabular-nums">{item.score}</span>
                </div>
                <div className="bg-muted mt-1 h-1.5 overflow-hidden rounded-full">
                  <div
                    className="from-cta-from to-cta-to h-full rounded-full bg-gradient-to-r"
                    style={{ width: `${item.score}%` }}
                  />
                </div>
              </li>
            ))}
          </ul>

          <div>
            <p className="text-sm font-semibold">{text.fixes}</p>
            <ol className="mt-2 space-y-2">
              {text.advice.map((item, index) => (
                <li key={item.sec}>
                  <button
                    type="button"
                    aria-pressed={index === active}
                    onClick={() => setActive(index)}
                    className={cn(
                      "rounded-control focus-visible:ring-ring flex w-full items-start gap-3 p-2 text-left text-sm transition-colors duration-200 focus-visible:ring-2 focus-visible:outline-none",
                      index === active ? "bg-primary-soft" : "hover:bg-muted",
                    )}
                  >
                    <span className="bg-primary/15 text-primary inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-xs font-semibold tabular-nums">
                      <Play className="h-3 w-3" aria-hidden="true" />
                      {formatTimecode(item.sec)}
                    </span>
                    <span className="min-w-0">
                      <span className="font-medium">{item.criterion}.</span> {item.text}
                    </span>
                  </button>
                </li>
              ))}
            </ol>
            <p className="text-muted-foreground mt-2 text-xs">{text.hint}</p>
          </div>
        </div>
      </div>
    </figure>
  );
}
