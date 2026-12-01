"use client";

import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { CalendarPlus, ChevronLeft, ChevronRight, Lightbulb } from "lucide-react";
import { useMemo, useState } from "react";

import { useUserId } from "@/components/shell/user-context";
import { VERDICT_TEXT } from "@/components/review/score-ring";
import { ErrorRetry } from "@/components/ui/error-retry";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { PostDialog } from "@/components/calendar/post-dialog";
import { getCalendar } from "@/lib/api-client";
import type { CalendarPost } from "@/lib/api-types";
import {
  addDays,
  addMonths,
  gridRange,
  isoDate,
  monthGrid,
  parseIsoDate,
  startOfMonth,
  startOfWeek,
} from "@/lib/calendar";
import { dateFormat } from "@/lib/format";
import { formatMessage, getMessages } from "@/lib/i18n";
import { getBrowserAccessToken } from "@/lib/supabase/token";
import { cn } from "@/lib/utils";

const messages = getMessages();
const text = messages.calendarPage;
const CALENDAR_QUERY_KEY = "calendar";
const dayTitle = dateFormat({ weekday: "long", day: "numeric", month: "long" });

type Editing = { post: CalendarPost | null; date: string } | null;

/** «Календарь»: месяц сеткой (на телефоне — список по дням), балл у каждого ролика. */
export function CalendarView() {
  const userId = useUserId();
  const queryClient = useQueryClient();
  const today = isoDate(new Date());
  const [month, setMonth] = useState(() => startOfMonth(new Date()));
  const [editing, setEditing] = useState<Editing>(null);
  const range = gridRange(month);

  const calendar = useQuery({
    queryKey: [CALENDAR_QUERY_KEY, userId, range.from, range.to],
    queryFn: async () => {
      const token = await getBrowserAccessToken();
      if (!token) throw new Error(messages.home.errors.sessionExpired);
      const result = await getCalendar(token, range);
      if (!result.ok) throw new Error(result.message);
      return result.data;
    },
    placeholderData: keepPreviousData,
  });

  // Неделя «сегодня» — отдельным запросом не нужна: сетка текущего месяца её содержит.
  const week = useQuery({
    queryKey: [CALENDAR_QUERY_KEY, userId, "week", today],
    queryFn: async () => {
      const token = await getBrowserAccessToken();
      if (!token) throw new Error(messages.home.errors.sessionExpired);
      const start = startOfWeek(new Date());
      const result = await getCalendar(token, {
        from: isoDate(start),
        to: isoDate(addDays(start, 6)),
      });
      if (!result.ok) throw new Error(result.message);
      return result.data.items;
    },
  });

  const byDay = useMemo(() => {
    const map = new Map<string, CalendarPost[]>();
    for (const item of calendar.data?.items ?? []) {
      map.set(item.planned_date, [...(map.get(item.planned_date) ?? []), item]);
    }
    return map;
  }, [calendar.data]);

  const weeks = monthGrid(month);
  const monthKey = month.getMonth();
  const monthDays = weeks.flat().filter((day) => day.getMonth() === monthKey);
  const listDays = monthDays.filter((day) => byDay.has(isoDate(day)) || isoDate(day) === today);

  async function refresh() {
    setEditing(null);
    await queryClient.invalidateQueries({ queryKey: [CALENDAR_QUERY_KEY] });
  }

  return (
    <div className="space-y-5">
      <WeekSummary items={week.data} />

      <section className="surface surface-glow animate-rise-in p-4 md:p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-1">
            <Button
              variant="ghost"
              size="icon"
              aria-label={text.prevMonth}
              onClick={() => setMonth(addMonths(month, -1))}
            >
              <ChevronLeft className="h-4 w-4" aria-hidden="true" />
            </Button>
            <h2 className="min-w-36 text-center text-lg font-semibold" aria-live="polite">
              {text.months[monthKey]} {month.getFullYear()}
            </h2>
            <Button
              variant="ghost"
              size="icon"
              aria-label={text.nextMonth}
              onClick={() => setMonth(addMonths(month, 1))}
            >
              <ChevronRight className="h-4 w-4" aria-hidden="true" />
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setMonth(startOfMonth(new Date()))}>
              {text.today}
            </Button>
          </div>
          <Button onClick={() => setEditing({ post: null, date: today })}>
            <CalendarPlus className="h-4 w-4" aria-hidden="true" />
            {text.add}
          </Button>
        </div>

        {calendar.isError ? (
          <ErrorRetry
            className="mt-4"
            message={text.loadError}
            retrying={calendar.isFetching}
            onRetry={() => void calendar.refetch()}
          />
        ) : calendar.isPending ? (
          <Skeleton className="mt-4 h-80 w-full" />
        ) : (
          <>
            {/* Компьютер и планшет: сетка месяца. */}
            <div className="mt-4 hidden md:block">
              <div className="text-muted-foreground grid grid-cols-7 gap-1 pb-1 text-xs font-medium">
                {text.weekdays.map((name) => (
                  <div key={name} className="px-2">
                    {name}
                  </div>
                ))}
              </div>
              <div className="grid grid-cols-7 gap-1">
                {weeks.flat().map((day) => {
                  const key = isoDate(day);
                  const items = byDay.get(key) ?? [];
                  const outside = day.getMonth() !== monthKey;
                  return (
                    <div
                      key={key}
                      className={cn(
                        "group/day rounded-control bg-muted/40 flex min-h-28 flex-col gap-1 p-1.5",
                        outside && "opacity-50",
                        key === today && "ring-primary ring-2",
                      )}
                    >
                      <button
                        type="button"
                        onClick={() => setEditing({ post: null, date: key })}
                        aria-label={formatMessage(text.dayLabel, {
                          date: dayTitle.format(day),
                          count: items.length,
                        })}
                        className="text-muted-foreground hover:text-foreground focus-visible:ring-ring flex items-center justify-between rounded-md px-1 text-xs focus-visible:ring-2 focus-visible:outline-none"
                      >
                        <span className={cn(key === today && "text-primary font-semibold")}>
                          {day.getDate()}
                        </span>
                        <CalendarPlus
                          className="h-3.5 w-3.5 opacity-0 transition-opacity group-hover/day:opacity-100"
                          aria-hidden="true"
                        />
                      </button>
                      {items.map((item) => (
                        <PostChip
                          key={item.id}
                          post={item}
                          compact
                          onOpen={() => setEditing({ post: item, date: key })}
                        />
                      ))}
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Телефон: список дней месяца с публикациями (и сегодня). */}
            <div className="mt-4 space-y-4 md:hidden">
              {listDays.length === 0 ? (
                <p className="text-muted-foreground text-sm">{text.emptyMonth}</p>
              ) : (
                listDays.map((day) => {
                  const key = isoDate(day);
                  const items = byDay.get(key) ?? [];
                  return (
                    <div key={key}>
                      <div className="flex items-center justify-between gap-2">
                        <h3
                          className={cn(
                            "text-sm font-semibold first-letter:uppercase",
                            key === today && "text-primary",
                          )}
                        >
                          {dayTitle.format(day)}
                        </h3>
                        <Button
                          variant="ghost"
                          size="icon"
                          aria-label={`${text.add}: ${dayTitle.format(day)}`}
                          onClick={() => setEditing({ post: null, date: key })}
                        >
                          <CalendarPlus className="h-4 w-4" aria-hidden="true" />
                        </Button>
                      </div>
                      <div className="mt-1 space-y-2">
                        {items.map((item) => (
                          <PostChip
                            key={item.id}
                            post={item}
                            onOpen={() => setEditing({ post: item, date: key })}
                          />
                        ))}
                      </div>
                    </div>
                  );
                })
              )}
            </div>
            {!calendar.data?.items.some(
              (item) => parseIsoDate(item.planned_date).getMonth() === monthKey,
            ) ? (
              <p className="text-muted-foreground mt-4 hidden text-sm md:block">
                {text.emptyMonth}
              </p>
            ) : null}
          </>
        )}
      </section>

      <AnimatePresence>
        {editing ? (
          <PostDialog
            post={editing.post}
            date={editing.date}
            onClose={() => setEditing(null)}
            onSaved={() => void refresh()}
          />
        ) : null}
      </AnimatePresence>
    </div>
  );
}

function WeekSummary({ items }: { items: CalendarPost[] | undefined }) {
  if (!items) return null;
  const planned = items.filter((item) => item.status === "planned");
  const scores = planned
    .map((item) => item.project?.score)
    .filter((score): score is number => typeof score === "number");
  const message =
    planned.length === 0
      ? text.weekEmpty
      : scores.length
        ? formatMessage(text.weekSummary, { count: planned.length, best: Math.max(...scores) })
        : formatMessage(text.weekSummaryNoScore, { count: planned.length });
  return (
    <p className="surface text-foreground animate-rise-in px-4 py-3 text-sm font-medium">
      {message}
    </p>
  );
}

function PostChip({
  post,
  compact = false,
  onOpen,
}: {
  post: CalendarPost;
  compact?: boolean;
  onOpen: () => void;
}) {
  const score = post.project?.score;
  const title = post.project?.title || post.title;
  const published = post.status === "published";
  return (
    <motion.button
      whileHover={{ y: -1 }}
      whileTap={{ scale: 0.97 }}
      type="button"
      onClick={onOpen}
      className={cn(
        "bg-card shadow-card hover:shadow-raised focus-visible:ring-ring flex w-full min-w-0 items-center gap-2 rounded-lg text-left transition-shadow duration-200 hover:shadow-[var(--elevation-raised),0_0_0_1px_var(--glow-ring)] focus-visible:ring-2 focus-visible:outline-none",
        compact ? "min-h-10 px-1.5 py-1 text-xs" : "min-h-14 px-3 py-2 text-sm",
        published && "opacity-70",
      )}
    >
      {typeof score === "number" ? (
        <span
          className={cn(
            "shrink-0 font-semibold tabular-nums",
            post.project?.verdict
              ? VERDICT_TEXT[post.project.verdict as keyof typeof VERDICT_TEXT]
              : "",
          )}
        >
          {compact ? score : `${score}/100`}
        </span>
      ) : post.project ? null : (
        <Lightbulb className="text-muted-foreground h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      )}
      <span className="min-w-0 flex-1">
        <span className={cn("block truncate", published && "line-through")}>{title}</span>
        {!compact ? (
          <span className="text-muted-foreground block truncate text-xs">
            {text.platforms[post.platform]} · {text.statuses[post.status]}
            {post.planned_time ? ` · ${post.planned_time.slice(0, 5)}` : ""}
          </span>
        ) : null}
      </span>
    </motion.button>
  );
}
