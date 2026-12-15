"use client";

import { useQuery } from "@tanstack/react-query";

import { PlanBadge, shownName } from "@/components/shell/plan-badge";
import { useUserId } from "@/components/shell/user-context";
import { formatMessage, getMessages } from "@/lib/i18n";
import { meQueryOptions } from "@/lib/me-query";
import { browserMeDeps } from "@/lib/me-query.browser";

/** Приветствие на главной: имя (или почта) и статус Free/Pro. Пока профиль грузится — пусто. */
export function HomeGreeting() {
  const userId = useUserId();
  const me = useQuery(meQueryOptions(userId, browserMeDeps));
  if (!me.data) return <div className="h-7" aria-hidden="true" />;
  const name = shownName(me.data);
  return (
    <p className="animate-fade-in flex min-w-0 items-center gap-2 text-lg font-medium">
      <span className="truncate">
        {name ? formatMessage(getMessages().profile.greeting, { name }) : null}
      </span>
      <PlanBadge pro={me.data.checks.paid_active} plan={me.data.plan} />
    </p>
  );
}
