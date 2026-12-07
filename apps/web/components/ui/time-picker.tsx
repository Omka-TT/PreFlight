"use client";

import { Clock } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";

import { FIELD_CLASS, FloatingPanel } from "@/components/ui/floating-panel";
import { getMessages } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const HOURS = Array.from({ length: 24 }, (_, hour) => String(hour).padStart(2, "0"));
/** Шаг минут — 5; уже сохранённая минута вне шага (например, 14:07) тоже в списке. */
const MINUTE_STEP = 5;

export function minuteOptions(current: string | undefined): string[] {
  const minutes = Array.from({ length: 60 / MINUTE_STEP }, (_, index) =>
    String(index * MINUTE_STEP).padStart(2, "0"),
  );
  if (current && /^\d{2}$/.test(current) && !minutes.includes(current)) {
    minutes.push(current);
    minutes.sort();
  }
  return minutes;
}

/**
 * Выбор времени в стиле PreFlight вместо системного поля времени (05.12.2026): две колонки —
 * часы 00-23 и минуты с шагом 5. Выбор минуты закрывает панель; час без минуты — «:00».
 * Значение — «ЧЧ:ММ», пусто — время не задано.
 */
export function TimePicker({
  id,
  value,
  onChange,
  clearable = true,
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
  const text = getMessages().pickers;
  const panelId = useId();
  const buttonRef = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [hour, minute] = value ? value.split(":") : [undefined, undefined];

  function close() {
    setOpen(false);
    buttonRef.current?.focus();
  }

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
        onClick={() => setOpen((state) => !state)}
        className={cn(FIELD_CLASS, open && "border-primary", className)}
      >
        <span className={cn("flex-1 tabular-nums", !value && "text-muted-foreground")}>
          {value || text.timePlaceholder}
        </span>
        <Clock className="text-muted-foreground h-4 w-4 shrink-0" aria-hidden="true" />
      </button>
      <FloatingPanel
        open={open}
        anchorRef={buttonRef}
        onClose={() => setOpen(false)}
        id={panelId}
        role="dialog"
        label={text.chooseTime}
        className="w-44 p-2"
      >
        <div className="flex gap-1">
          <TimeColumn
            items={HOURS}
            selected={hour}
            label={text.hours}
            autoFocus
            onPick={(item) => onChange(`${item}:${minute ?? "00"}`)}
          />
          <TimeColumn
            items={minuteOptions(minute)}
            selected={minute}
            label={text.minutes}
            onPick={(item) => {
              onChange(`${hour ?? "12"}:${item}`);
              close();
            }}
          />
        </div>
        {clearable && value ? (
          <div className="border-border mt-2 border-t pt-2">
            <button
              type="button"
              onClick={() => {
                onChange("");
                close();
              }}
              className="text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-ring min-h-9 w-full cursor-pointer rounded-lg text-sm transition-colors duration-150 focus-visible:ring-2 focus-visible:outline-none"
            >
              {text.clear}
            </button>
          </div>
        ) : null}
      </FloatingPanel>
    </>
  );
}

/** Колонка часов или минут: выбранное — по центру при открытии, стрелки двигают фокус. */
function TimeColumn({
  items,
  selected,
  label,
  autoFocus = false,
  onPick,
}: {
  items: string[];
  selected: string | undefined;
  label: string;
  autoFocus?: boolean;
  onPick: (item: string) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      const column = ref.current;
      const active = column?.querySelector<HTMLElement>("[aria-selected=true]");
      if (column && active) {
        column.scrollTop = active.offsetTop - column.clientHeight / 2 + active.clientHeight / 2;
      }
      if (autoFocus) {
        (active ?? column?.querySelector<HTMLElement>("button"))?.focus({ preventScroll: true });
      }
    });
    return () => cancelAnimationFrame(frame);
    // Только при открытии панели: дальше колонку прокручивает сам человек.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="flex min-w-0 flex-1 flex-col">
      <p className="text-muted-foreground px-2 pb-1 text-center text-xs">{label}</p>
      <div
        ref={ref}
        role="listbox"
        aria-label={label}
        onKeyDown={(event) => {
          if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
          event.preventDefault();
          const buttons = [...(ref.current?.querySelectorAll("button") ?? [])];
          const index = buttons.findIndex((item) => item === document.activeElement);
          buttons[index + (event.key === "ArrowDown" ? 1 : -1)]?.focus();
        }}
        className="relative max-h-56 overflow-y-auto overscroll-contain"
      >
        {items.map((item) => {
          const active = item === selected;
          return (
            <button
              key={item}
              type="button"
              role="option"
              aria-selected={active}
              onClick={() => onPick(item)}
              className={cn(
                "focus-visible:bg-muted flex min-h-9 w-full cursor-pointer items-center justify-center rounded-lg text-sm tabular-nums transition-colors duration-150 outline-none",
                active ? "cta font-semibold" : "text-muted-foreground hover:bg-muted",
              )}
            >
              {item}
            </button>
          );
        })}
      </div>
    </div>
  );
}
