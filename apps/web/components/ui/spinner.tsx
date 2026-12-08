import { LoaderCircle } from "lucide-react";

import { getMessages } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/**
 * Крутящаяся окружность ожидания. При «меньше движения» не вращается, а мягко мерцает
 * (globals.css): индикатор не замирает, и не кажется, что сайт завис.
 */
export function Spinner({ className }: { className?: string }) {
  return (
    <LoaderCircle className={cn("h-4 w-4 shrink-0 animate-spin", className)} aria-hidden="true" />
  );
}

/** Ожидание целого блока или страницы: спиннер по центру и подпись для экранного диктора. */
export function PageSpinner({ label, className }: { label?: string; className?: string }) {
  const text = label ?? getMessages().common.loading;
  return (
    <div
      role="status"
      aria-live="polite"
      className={cn(
        "text-muted-foreground flex min-h-40 flex-col items-center justify-center gap-3 text-sm",
        className,
      )}
    >
      <Spinner className="text-primary h-7 w-7" />
      <span>{text}</span>
    </div>
  );
}
