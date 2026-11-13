import Link from "next/link";

import type { PlanName } from "@/lib/api-client";
import { formatMessage, getMessages } from "@/lib/i18n";
import { cn, usagePercent } from "@/lib/utils";

export interface UsageInfo {
  plan: PlanName;
  minutesUsed: number;
  minutesLimit: number;
}

/** Остаток минут обработки и кнопка перехода к тарифам. */
export function UsageMeter({ usage, collapsed }: { usage: UsageInfo | null; collapsed: boolean }) {
  const messages = getMessages();

  if (collapsed) {
    return null;
  }
  if (usage === null) {
    return (
      <p role="status" className="text-muted-foreground px-1 text-xs">
        {messages.usage.unavailable}
      </p>
    );
  }

  const percent = usagePercent(usage.minutesUsed, usage.minutesLimit);
  return (
    <div className="rounded-control border-border bg-card border p-3">
      <div className="flex items-center justify-between text-xs">
        <span className="text-muted-foreground">{messages.usage.title}</span>
        <span className="font-medium">{messages.usage.plans[usage.plan]}</span>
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
          used: Math.round(usage.minutesUsed),
          limit: usage.minutesLimit,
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
