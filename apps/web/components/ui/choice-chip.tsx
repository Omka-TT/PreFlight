import { Check } from "lucide-react";

import { cn } from "@/lib/utils";

/** Кнопка-«таблетка» выбора: одна из списка (radio) или несколько (checkbox). */
export function ChoiceChip({
  label,
  selected,
  multiple = false,
  disabled,
  onClick,
}: {
  label: string;
  selected: boolean;
  multiple?: boolean;
  disabled?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      role={multiple ? "checkbox" : "radio"}
      aria-checked={selected}
      disabled={disabled}
      onClick={onClick}
      className={cn(
        "focus-visible:ring-ring inline-flex min-h-10 cursor-pointer items-center gap-1.5 rounded-full px-4 text-sm font-medium transition-[transform,background-color,color] duration-150 focus-visible:ring-2 focus-visible:outline-none active:scale-[0.97] disabled:cursor-not-allowed disabled:opacity-50",
        selected
          ? "bg-primary text-primary-foreground"
          : "bg-muted text-foreground hover:bg-primary-soft",
      )}
    >
      {selected ? <Check className="h-4 w-4" aria-hidden="true" /> : null}
      {label}
    </button>
  );
}
