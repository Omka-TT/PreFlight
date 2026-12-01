"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Info, Minus, MessageCircle } from "lucide-react";
import { useState } from "react";

import { ErrorRetry } from "@/components/ui/error-retry";
import { Button } from "@/components/ui/button";
import { PaywallMessage } from "@/components/billing/pay-link";
import { UPSELL_QUERY_KEY } from "@/components/billing/upsell-banner";
import { Skeleton } from "@/components/ui/skeleton";
import { getCompare } from "@/lib/api-client";
import type { AdviceMove, Compare, ScoreDelta, Version } from "@/lib/api-types";
import { formatMessage, getMessages } from "@/lib/i18n";
import { formatDelta, formatTimecode } from "@/lib/review-query";
import { ApiQueryError } from "@/lib/review-query";
import { getBrowserAccessToken } from "@/lib/supabase/token";
import { cn } from "@/lib/utils";

const text = getMessages().compare;

const CHANGE_STYLE = {
  up: { icon: ArrowUp, className: "text-success", label: text.up },
  down: { icon: ArrowDown, className: "text-danger", label: text.down },
  same: { icon: Minus, className: "text-muted-foreground", label: text.same },
} as const;

interface CompareViewProps {
  projectId: string;
  versions: Version[];
  onAskCoach: () => void;
}

/** Две проверенные версии: разница с порогом шума и судьба каждого замечания. */
export function CompareView({ projectId, versions, onAskCoach }: CompareViewProps) {
  const checked = versions.filter((item) => item.report_id !== null);
  const [before, setBefore] = useState(checked.at(-2)?.video_id ?? "");
  const [after, setAfter] = useState(checked.at(-1)?.video_id ?? "");
  const queryClient = useQueryClient();
  const compare = useQuery({
    queryKey: ["compare", projectId, before, after],
    enabled: Boolean(before && after && before !== after),
    queryFn: async (): Promise<Compare> => {
      const token = await getBrowserAccessToken();
      if (!token) throw new Error(getMessages().home.errors.sessionExpired);
      const result = await getCompare(token, projectId, before, after);
      if (!result.ok) throw new ApiQueryError(result.message, result.status);
      // «Оценка выросла» появляется после сравнения.
      void queryClient.invalidateQueries({ queryKey: [UPSELL_QUERY_KEY] });
      return result.data;
    },
    staleTime: Infinity,
  });

  const picker = (value: string, onChange: (next: string) => void, label: string) => (
    <label className="flex items-center gap-2 text-sm">
      <span className="text-muted-foreground">{label}</span>
      <select
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="rounded-control border-input bg-background h-9 border px-2 text-sm"
      >
        {checked.map((item) => (
          <option key={item.video_id} value={item.video_id}>
            {formatMessage(getMessages().versions.optionScore, {
              number: item.version_number,
              score: item.score ?? 0,
            })}
          </option>
        ))}
      </select>
    </label>
  );

  return (
    <section className="surface space-y-4 p-5">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="mr-auto font-semibold">{text.title}</h2>
        {picker(before, setBefore, text.before)}
        {picker(after, setAfter, text.after)}
      </div>
      {compare.isPending ? (
        <Skeleton className="h-40" />
      ) : compare.isError ? (
        compare.error instanceof ApiQueryError && compare.error.status === 402 ? (
          <PaywallMessage message={compare.error.message} status={402} />
        ) : (
          <ErrorRetry
            message={`${text.loadError}: ${compare.error.message}`}
            retrying={compare.isFetching}
            onRetry={() => void compare.refetch()}
          />
        )
      ) : (
        <CompareBody data={compare.data} onAskCoach={onAskCoach} />
      )}
    </section>
  );
}

function CompareBody({ data, onAskCoach }: { data: Compare; onAskCoach: () => void }) {
  return (
    <div className="space-y-5">
      {data.approximate ? (
        <div className="rounded-control bg-warning/10 text-warning flex items-start gap-2 p-3 text-sm">
          <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <div>
            <p className="font-medium">{text.approximate}</p>
            {data.approximate_reasons.map((reason) => (
              <p key={reason} className="text-xs">
                {reason}
              </p>
            ))}
          </div>
        </div>
      ) : null}
      <DeltaRow item={data.total} large />
      <div className="grid gap-5 md:grid-cols-2">
        <div>
          <h3 className="text-muted-foreground text-xs font-medium">{text.criteria}</h3>
          <ul className="mt-2 space-y-1.5">
            {data.criteria.map((item) => (
              <li key={item.key}>
                <DeltaRow item={item} />
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h3 className="text-muted-foreground text-xs font-medium">{text.subscores}</h3>
          <ul className="mt-2 space-y-1.5">
            {data.subscores.map((item) => (
              <li key={item.key}>
                <DeltaRow item={item} />
              </li>
            ))}
          </ul>
        </div>
      </div>
      <div className="grid gap-4 md:grid-cols-3">
        <AdviceList title={text.gone} items={data.advice_gone} kind="gone" />
        <AdviceList title={text.remaining} items={data.advice_remaining} kind="remaining" />
        <AdviceList title={text.new} items={data.advice_new} kind="new" />
      </div>
      <p className="text-muted-foreground text-xs">{data.noise_note}</p>
      <p className="text-muted-foreground text-xs">{data.disclaimer}</p>
      <Button variant="secondary" size="sm" onClick={onAskCoach}>
        <MessageCircle className="h-4 w-4" aria-hidden="true" />
        {text.askCoach}
      </Button>
    </div>
  );
}

function DeltaRow({ item, large = false }: { item: ScoreDelta; large?: boolean }) {
  const style = CHANGE_STYLE[item.change];
  const Icon = style.icon;
  return (
    <div className={cn("flex flex-wrap items-baseline gap-x-3", large ? "text-lg" : "text-sm")}>
      <span className={cn("min-w-28", large ? "font-semibold" : "")}>
        {item.key === "total" ? text.total : item.title}
      </span>
      <span>
        {item.before} → {item.after}
      </span>
      <span className={cn("inline-flex items-center gap-1 text-xs", style.className)}>
        <Icon className="h-3.5 w-3.5" aria-hidden="true" />
        {formatDelta(item.delta)} · {style.label}
      </span>
    </div>
  );
}

function AdviceList({
  title,
  items,
  kind,
}: {
  title: string;
  items: AdviceMove[];
  kind: "gone" | "remaining" | "new";
}) {
  return (
    <div>
      <h3
        className={cn(
          "text-xs font-medium",
          kind === "gone"
            ? "text-success"
            : kind === "new"
              ? "text-danger"
              : "text-muted-foreground",
        )}
      >
        {title}
      </h3>
      {items.length === 0 ? (
        <p className="text-muted-foreground mt-2 text-xs">{text.none}</p>
      ) : (
        <ul className="mt-2 space-y-2">
          {items.map((item) => (
            <li key={item.id} className="text-sm">
              <span className="font-medium">{item.title}</span>{" "}
              <span className="text-muted-foreground text-xs">· {item.source}</span>
              <p className="text-muted-foreground text-xs">{placeLabel(item, kind)}</p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function placeLabel(item: AdviceMove, kind: "gone" | "remaining" | "new"): string {
  const time = (value: number | null | undefined) =>
    value === null || value === undefined ? "—" : formatTimecode(value);
  if (kind === "remaining") {
    return formatMessage(text.moved, {
      before: time(item.before_sec),
      after: time(item.after_sec),
    });
  }
  const seconds = kind === "gone" ? item.before_sec : item.after_sec;
  return seconds === null || seconds === undefined
    ? ""
    : formatMessage(text.at, { time: formatTimecode(seconds) });
}
