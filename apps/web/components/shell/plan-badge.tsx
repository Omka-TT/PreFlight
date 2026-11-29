import { getMessages } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/**
 * Статус доступа рядом с именем: Pro — пока действует оплаченный период (градиент и свечение),
 * иначе спокойный Free.
 */
export function PlanBadge({ pro, className }: { pro: boolean; className?: string }) {
  const text = getMessages().profile;
  return (
    <span
      title={pro ? text.proHint : text.freeHint}
      className={cn(
        "inline-flex h-5 shrink-0 items-center rounded-full px-2 text-[0.7rem] leading-none font-semibold tracking-wide",
        pro ? "cta shadow-glow" : "bg-primary-soft text-primary",
        className,
      )}
    >
      {pro ? text.pro : text.free}
    </span>
  );
}

/** Как показать пользователя: введённое имя, иначе почта. */
export function shownName(me: { display_name?: string | null; email?: string | null }): string {
  return me.display_name?.trim() || me.email || "";
}
