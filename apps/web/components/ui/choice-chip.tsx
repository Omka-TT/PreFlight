"use client";

import { AnimatePresence, motion } from "framer-motion";
import { Check } from "lucide-react";

import { cn } from "@/lib/utils";

/**
 * Кнопка-«таблетка» выбора: одна из списка (radio) или несколько (checkbox).
 * Активная подложка «перетекает» между вариантами одной группы (layoutGroup → layoutId),
 * у множественного выбора — проявляется; нажатие — лёгкое сжатие (полировка 01.12.2026).
 */
export function ChoiceChip({
  label,
  selected,
  multiple = false,
  layoutGroup,
  disabled,
  onClick,
}: {
  label: string;
  selected: boolean;
  multiple?: boolean;
  /** Имя группы для перетекания подложки (только одиночный выбор). */
  layoutGroup?: string;
  disabled?: boolean;
  onClick: () => void;
}) {
  const flowing = !multiple && layoutGroup !== undefined;
  return (
    <motion.button
      type="button"
      role={multiple ? "checkbox" : "radio"}
      aria-checked={selected}
      disabled={disabled}
      onClick={onClick}
      whileTap={{ scale: 0.97 }}
      className={cn(
        "focus-visible:ring-ring relative inline-flex min-h-10 cursor-pointer items-center gap-1.5 rounded-full px-4 text-sm font-medium transition-colors duration-200 focus-visible:ring-2 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-50",
        selected
          ? "text-primary-foreground"
          : "bg-muted text-foreground hover:bg-primary-soft hover:shadow-[0_0_0_1px_var(--glow-ring)]",
      )}
    >
      {flowing ? (
        selected ? (
          <motion.span
            layoutId={`chip-${layoutGroup}`}
            aria-hidden="true"
            className="bg-primary absolute inset-0 rounded-full"
            transition={{ type: "spring", stiffness: 500, damping: 38 }}
          />
        ) : null
      ) : (
        <AnimatePresence initial={false}>
          {selected ? (
            <motion.span
              key="on"
              aria-hidden="true"
              className="bg-primary absolute inset-0 rounded-full"
              initial={{ opacity: 0, scale: 0.9 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: 0.9 }}
              transition={{ duration: 0.18 }}
            />
          ) : null}
        </AnimatePresence>
      )}
      <span className="relative inline-flex items-center gap-1.5">
        {selected ? <Check className="h-4 w-4" aria-hidden="true" /> : null}
        {label}
      </span>
    </motion.button>
  );
}
