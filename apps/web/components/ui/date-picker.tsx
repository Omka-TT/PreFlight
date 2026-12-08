"use client";

import { CalendarDays, ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";

import { FIELD_CLASS, FloatingPanel } from "@/components/ui/floating-panel";
import { addDays, addMonths, isoDate, monthGrid, parseIsoDate, startOfMonth } from "@/lib/calendar";
import { getMessages } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/** «2026-12-07» → «07.12.2026»; пусто или не дата — пусто. */
export function formatPickerDate(value: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  return match ? `${match[3]}.${match[2]}.${match[1]}` : "";
}

/**
 * Выбор даты в стиле PreFlight вместо системного поля даты (05.12.2026): системный календарь
 * рисовался светлым окном и писал месяцы и «Сегодня» на языке браузера, а не сайта. Здесь
 * месяцы, дни недели (с понедельника), «Сегодня» и шаблон «дд.мм.гггг» — из словаря.
 * Значение — строка «ГГГГ-ММ-ДД» (как у системного поля), пусто — дата не выбрана.
 */
export function DatePicker({
  id,
  value,
  onChange,
  clearable = false,
  disabled = false,
  className,
}: {
  id?: string;
  value: string;
  onChange: (value: string) => void;
  clearable?: boolean;
  disabled?: boolean;
  className?: string;
}) {
  const messages = getMessages();
  const text = messages.pickers;
  const calendar = messages.calendarPage;
  const panelId = useId();
  const buttonRef = useRef<HTMLButtonElement>(null);
  const gridRef = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [month, setMonth] = useState(() => startOfMonth(value ? parseIsoDate(value) : new Date()));
  // День под фокусом клавиатуры (стрелки двигают его по сетке).
  const [focusDay, setFocusDay] = useState(() => (value ? parseIsoDate(value) : new Date()));
  const today = isoDate(new Date());

  function toggle() {
    if (!open) {
      // Открытие — месяц выбранной даты (или сегодняшний), фокус на ней.
      const start = value ? parseIsoDate(value) : new Date();
      setMonth(startOfMonth(start));
      setFocusDay(start);
    }
    setOpen((state) => !state);
  }

  useEffect(() => {
    if (!open) return;
    const frame = requestAnimationFrame(() => {
      gridRef.current
        ?.querySelector<HTMLButtonElement>(`[data-day="${isoDate(focusDay)}"]`)
        ?.focus();
    });
    return () => cancelAnimationFrame(frame);
  }, [open, focusDay]);

  function close() {
    setOpen(false);
    buttonRef.current?.focus();
  }

  function pick(day: string) {
    onChange(day);
    close();
  }

  function moveFocus(days: number) {
    const next = addDays(focusDay, days);
    setFocusDay(next);
    if (next.getMonth() !== month.getMonth() || next.getFullYear() !== month.getFullYear()) {
      setMonth(startOfMonth(next));
    }
  }

  function onGridKey(event: KeyboardEvent<HTMLDivElement>) {
    const steps: Record<string, number> = {
      ArrowLeft: -1,
      ArrowRight: 1,
      ArrowUp: -7,
      ArrowDown: 7,
    };
    const step = steps[event.key];
    if (step !== undefined) {
      event.preventDefault();
      moveFocus(step);
    }
  }

  const shown = formatPickerDate(value);
  const weeks = monthGrid(month);

  return (
    <>
      <button
        ref={buttonRef}
        id={id}
        type="button"
        disabled={disabled}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        onClick={toggle}
        className={cn(FIELD_CLASS, open && "border-primary", className)}
      >
        <span className={cn("flex-1 tabular-nums", !shown && "text-muted-foreground")}>
          {shown || text.datePlaceholder}
        </span>
        <CalendarDays className="text-muted-foreground h-4 w-4 shrink-0" aria-hidden="true" />
      </button>
      <FloatingPanel
        open={open}
        anchorRef={buttonRef}
        onClose={() => setOpen(false)}
        id={panelId}
        role="dialog"
        label={text.chooseDate}
        className="w-[18rem] p-3"
      >
        <div className="flex items-center justify-between gap-2">
          <button
            type="button"
            aria-label={calendar.prevMonth}
            onClick={() => setMonth((current) => addMonths(current, -1))}
            className="hover:bg-muted focus-visible:ring-ring flex h-9 w-9 cursor-pointer items-center justify-center rounded-lg transition-colors duration-150 focus-visible:ring-2 focus-visible:outline-none"
          >
            <ChevronLeft className="h-4 w-4" aria-hidden="true" />
          </button>
          <p className="text-sm font-semibold" aria-live="polite">
            {calendar.months[month.getMonth()]} {month.getFullYear()}
          </p>
          <button
            type="button"
            aria-label={calendar.nextMonth}
            onClick={() => setMonth((current) => addMonths(current, 1))}
            className="hover:bg-muted focus-visible:ring-ring flex h-9 w-9 cursor-pointer items-center justify-center rounded-lg transition-colors duration-150 focus-visible:ring-2 focus-visible:outline-none"
          >
            <ChevronRight className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
        <div className="text-muted-foreground mt-2 grid grid-cols-7 text-center text-xs">
          {calendar.weekdays.map((day) => (
            <span key={day} className="py-1">
              {day}
            </span>
          ))}
        </div>
        <div ref={gridRef} role="grid" onKeyDown={onGridKey} className="grid grid-cols-7 gap-0.5">
          {weeks.flat().map((day) => {
            const key = isoDate(day);
            const outside = day.getMonth() !== month.getMonth();
            const selected = key === value;
            return (
              <button
                key={key}
                type="button"
                data-day={key}
                tabIndex={key === isoDate(focusDay) ? 0 : -1}
                aria-pressed={selected}
                aria-current={key === today ? "date" : undefined}
                aria-label={`${formatPickerDate(key)}`}
                onClick={() => pick(key)}
                className={cn(
                  "focus-visible:ring-ring flex h-9 cursor-pointer items-center justify-center rounded-lg text-sm tabular-nums transition-colors duration-150 focus-visible:ring-2 focus-visible:outline-none",
                  selected
                    ? "cta font-semibold"
                    : key === today
                      ? "text-primary hover:bg-muted font-semibold"
                      : "hover:bg-muted",
                  outside && !selected && "text-muted-foreground/60",
                )}
              >
                {day.getDate()}
              </button>
            );
          })}
        </div>
        <div className="border-border mt-2 flex items-center justify-between gap-2 border-t pt-2">
          <button
            type="button"
            onClick={() => pick(today)}
            className="text-primary hover:bg-muted focus-visible:ring-ring min-h-9 cursor-pointer rounded-lg px-2 text-sm font-medium transition-colors duration-150 focus-visible:ring-2 focus-visible:outline-none"
          >
            {text.today}
          </button>
          {clearable && value ? (
            <button
              type="button"
              onClick={() => pick("")}
              className="text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-ring min-h-9 cursor-pointer rounded-lg px-2 text-sm transition-colors duration-150 focus-visible:ring-2 focus-visible:outline-none"
            >
              {text.clear}
            </button>
          ) : null}
        </div>
      </FloatingPanel>
    </>
  );
}
