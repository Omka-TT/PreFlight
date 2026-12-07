"use client";

import { Check, ChevronDown } from "lucide-react";
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";

import { FIELD_CLASS, FloatingPanel } from "@/components/ui/floating-panel";
import { cn } from "@/lib/utils";

export interface SelectOption<T extends string = string> {
  value: T;
  label: string;
  /** Пояснение справа серым (например, балл проекта). */
  hint?: string;
}

/**
 * Выпадающий список в стиле PreFlight вместо системного списка (05.12.2026): системный
 * список рисовался светлым окном поверх тёмной темы. Матовое стекло, галочка у выбранного,
 * клик вне и Escape закрывают, стрелки, Home/End и Enter выбирают.
 */
export function Select<T extends string>({
  id,
  value,
  options,
  onChange,
  placeholder,
  disabled = false,
  className,
  "aria-label": ariaLabel,
}: {
  id?: string;
  value: T | "";
  options: readonly SelectOption<T>[];
  onChange: (value: T) => void;
  placeholder?: string;
  disabled?: boolean;
  className?: string;
  "aria-label"?: string;
}) {
  const listId = useId();
  const buttonRef = useRef<HTMLButtonElement>(null);
  const optionRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const [open, setOpen] = useState(false);
  const selected = options.find((item) => item.value === value);

  useEffect(() => {
    if (!open) return;
    // Фокус на выбранном пункте: с клавиатуры сразу видно, где выбор.
    const index = Math.max(
      options.findIndex((item) => item.value === value),
      0,
    );
    const frame = requestAnimationFrame(() => optionRefs.current[index]?.focus());
    return () => cancelAnimationFrame(frame);
  }, [open, options, value]);

  function close() {
    setOpen(false);
    buttonRef.current?.focus();
  }

  function pick(next: T) {
    onChange(next);
    close();
  }

  function onListKey(event: KeyboardEvent<HTMLDivElement>) {
    const index = optionRefs.current.findIndex((item) => item === document.activeElement);
    const last = options.length - 1;
    const move = (next: number) => {
      event.preventDefault();
      optionRefs.current[next]?.focus();
    };
    if (event.key === "ArrowDown") move(index >= last ? 0 : index + 1);
    else if (event.key === "ArrowUp") move(index <= 0 ? last : index - 1);
    else if (event.key === "Home") move(0);
    else if (event.key === "End") move(last);
    else if (event.key === "Tab") setOpen(false);
  }

  return (
    <>
      <button
        ref={buttonRef}
        id={id}
        type="button"
        disabled={disabled}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        aria-label={ariaLabel}
        onClick={() => setOpen((state) => !state)}
        onKeyDown={(event) => {
          if ((event.key === "ArrowDown" || event.key === "ArrowUp") && !open) {
            event.preventDefault();
            setOpen(true);
          }
        }}
        className={cn(FIELD_CLASS, open && "border-primary", className)}
      >
        <span className={cn("min-w-0 flex-1 truncate", !selected && "text-muted-foreground")}>
          {selected ? selected.label : (placeholder ?? "")}
        </span>
        {selected?.hint ? (
          <span className="text-muted-foreground shrink-0 text-xs">{selected.hint}</span>
        ) : null}
        <ChevronDown
          className={cn(
            "text-muted-foreground h-4 w-4 shrink-0 transition-transform duration-200",
            open && "rotate-180",
          )}
          aria-hidden="true"
        />
      </button>
      <FloatingPanel
        open={open}
        anchorRef={buttonRef}
        onClose={() => setOpen(false)}
        matchWidth
        id={listId}
        role="listbox"
        label={ariaLabel}
        className="max-h-72 overflow-y-auto"
      >
        <div onKeyDown={onListKey}>
          {options.map((item, index) => {
            const active = item.value === value;
            return (
              <button
                key={item.value}
                ref={(node) => {
                  optionRefs.current[index] = node;
                }}
                type="button"
                role="option"
                aria-selected={active}
                onClick={() => pick(item.value)}
                className={cn(
                  "hover:bg-muted focus-visible:bg-muted flex min-h-10 w-full cursor-pointer items-center gap-2 rounded-lg px-3 text-left text-sm transition-colors duration-150 outline-none",
                  active ? "text-foreground font-medium" : "text-muted-foreground",
                )}
              >
                <span className="min-w-0 flex-1 truncate">{item.label}</span>
                {item.hint ? <span className="shrink-0 text-xs">{item.hint}</span> : null}
                <Check
                  className={cn("text-primary h-4 w-4 shrink-0", !active && "invisible")}
                  aria-hidden="true"
                />
              </button>
            );
          })}
        </div>
      </FloatingPanel>
    </>
  );
}
