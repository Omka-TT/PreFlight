"use client";

import { dateFormat } from "@/lib/format";
import { useQuery } from "@tanstack/react-query";
import { LoaderCircle, Sparkles } from "lucide-react";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { formatMessage, getMessages } from "@/lib/i18n";
import { meQueryOptions } from "@/lib/me-query";
import { browserMeDeps } from "@/lib/me-query.browser";
import { showDevBadges } from "@/lib/dev-badges";
import { cn } from "@/lib/utils";

const dateFormatter = dateFormat({ day: "numeric", month: "short" });

/**
 * Остаток проверок (бесплатных за всё время или оплаченных за период) и кнопка «Улучшить тариф».
 * Данные загружаются в браузере с повторами; блок никогда не остаётся пустым:
 * либо загрузка, либо данные, либо сообщение с кнопкой «Повторить».
 */
export function UsageMeter({ userId, collapsed }: { userId: string; collapsed: boolean }) {
  const messages = getMessages();
  const query = useQuery(meQueryOptions(userId, browserMeDeps));

  if (collapsed) {
    return null;
  }

  if (query.isPending) {
    return (
      <div role="status" aria-label={messages.usage.loading} className="surface p-3">
        <p className="text-muted-foreground text-xs">
          {query.failureCount > 0 ? messages.usage.retrying : messages.usage.loading}
        </p>
        <Skeleton className="mt-2 h-1.5 w-full rounded-full" />
        <Skeleton className="mt-3 h-9 w-full" />
      </div>
    );
  }

  if (query.isError) {
    return (
      <div role="alert" className="surface p-3">
        <p className="text-xs">{messages.usage.unavailable}</p>
        <Button
          variant="secondary"
          size="sm"
          className="mt-3 w-full"
          disabled={query.isFetching}
          onClick={() => void query.refetch()}
        >
          {query.isFetching ? (
            <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
          ) : null}
          {messages.common.retry}
        </Button>
      </div>
    );
  }

  const { checks } = query.data;
  const paid = checks.paid_active;
  const left = paid ? checks.paid_left : checks.free_left;
  const total = paid ? checks.paid_limit : checks.free_total;
  const percent = total > 0 ? Math.round(((total - left) / total) * 100) : 100;

  return (
    <div className="surface p-3">
      {query.data.limits_disabled && showDevBadges() ? (
        <p
          role="status"
          className="bg-warning/15 text-warning rounded-control mb-2 px-2 py-1 text-xs font-medium"
        >
          {messages.usage.limitsOff}
        </p>
      ) : null}
      <div className="flex items-center justify-between gap-2 text-xs">
        <span className="text-muted-foreground truncate">
          {paid && checks.paid_ends_at
            ? formatMessage(messages.usage.paidTitle, {
                date: dateFormatter.format(new Date(checks.paid_ends_at)),
              })
            : messages.usage.freeTitle}
        </span>
        <span className="font-medium tabular-nums">
          {paid ? `${left} / ${total}` : formatMessage(messages.usage.freeValue, { left, total })}
        </span>
      </div>
      <div
        role="progressbar"
        aria-label={
          paid
            ? formatMessage(messages.usage.paidValue, { left, limit: total })
            : messages.usage.freeTitle
        }
        aria-valuemin={0}
        aria-valuemax={total}
        aria-valuenow={total - left}
        className="bg-muted mt-2 h-1.5 overflow-hidden rounded-full"
      >
        <div
          className={cn(
            "h-full rounded-full transition-[width] duration-200",
            left === 0 ? "bg-danger" : "bg-primary",
          )}
          style={{ width: `${percent}%` }}
        />
      </div>
      <p className={cn("mt-2 text-xs", left === 0 ? "text-danger" : "text-muted-foreground")}>
        {left === 0
          ? messages.usage.noChecks
          : formatMessage(messages.usage.lengthHint, {
              seconds: paid ? checks.paid_max_video_sec : checks.free_max_video_sec,
            })}
      </p>
      <Link
        href="/billing"
        className="rounded-control shine cta hover:shadow-glow focus-visible:ring-ring mt-3 flex h-9 items-center justify-center gap-1.5 text-sm font-semibold transition-[transform,box-shadow] duration-200 ease-out hover:-translate-y-0.5 focus-visible:ring-2 focus-visible:outline-none active:scale-[0.97]"
      >
        <Sparkles className="h-4 w-4" aria-hidden="true" />
        {messages.usage.upgrade}
      </Link>
    </div>
  );
}
