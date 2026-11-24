"use client";

import { useQuery } from "@tanstack/react-query";
import { LoaderCircle } from "lucide-react";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { formatMessage, getMessages } from "@/lib/i18n";
import { meQueryOptions } from "@/lib/me-query";
import { browserMeDeps } from "@/lib/me-query.browser";
import { cn, usagePercent } from "@/lib/utils";

/**
 * Остаток минут обработки и кнопка перехода к тарифам.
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
      <div
        role="status"
        aria-label={messages.usage.loading}
        className="rounded-control border-border bg-card border p-3"
      >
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
      <div role="alert" className="rounded-control border-border bg-card border p-3">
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

  const { plan, usage } = query.data;
  const percent = usagePercent(usage.minutes_used, usage.minutes_limit);

  return (
    <div className="rounded-control border-border bg-card border p-3">
      {query.data.limits_disabled ? (
        <p
          role="status"
          className="bg-warning/15 text-warning rounded-control mb-2 px-2 py-1 text-xs font-medium"
        >
          {messages.usage.limitsOff}
        </p>
      ) : null}
      <div className="flex items-center justify-between text-xs">
        <span className="text-muted-foreground">{messages.usage.title}</span>
        <span className="font-medium">{messages.usage.plans[plan]}</span>
      </div>
      <div
        role="progressbar"
        aria-label={messages.usage.title}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
        className="bg-muted mt-2 h-1.5 overflow-hidden rounded-full"
      >
        <div
          className={cn(
            "h-full rounded-full transition-[width] duration-200",
            percent >= 90 ? "bg-danger" : "from-accent-from to-accent-to bg-linear-to-r",
          )}
          style={{ width: `${percent}%` }}
        />
      </div>
      <p className="mt-2 text-xs">
        {formatMessage(messages.usage.value, {
          used: Math.round(usage.minutes_used),
          limit: usage.minutes_limit,
        })}
      </p>
      <Link
        href="/billing"
        className="rounded-control from-accent-from to-accent-to text-primary-foreground focus-visible:ring-ring mt-3 flex h-9 items-center justify-center bg-linear-to-r text-sm font-medium transition duration-200 hover:opacity-90 focus-visible:ring-2 focus-visible:outline-none"
      >
        {messages.usage.upgrade}
      </Link>
    </div>
  );
}
