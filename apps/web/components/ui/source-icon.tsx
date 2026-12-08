import { EqualApproximately, RulerDimensionLine, Sparkles, type LucideIcon } from "lucide-react";

import { getMessages } from "@/lib/i18n";
import { sourceKind, type SourceKind } from "@/lib/report";
import { cn } from "@/lib/utils";

const text = getMessages().review.report.sources;

const ICONS: Record<SourceKind, readonly LucideIcon[]> = {
  measured: [RulerDimensionLine],
  estimate: [EqualApproximately],
  ai: [Sparkles],
  mixed: [RulerDimensionLine, Sparkles],
};

/**
 * Источник оценки значком. Подсказка открывается наведением, фокусом и нажатием; подпись для
 * чтения с экрана — та же. Незнакомая подпись остаётся словами.
 */
export function SourceIcon({ source, className }: { source: string; className?: string }) {
  const kind = sourceKind(source);
  if (!kind) {
    return <span className="text-muted-foreground text-xs">{source}</span>;
  }
  return (
    <button
      type="button"
      aria-label={text[kind]}
      className={cn(
        "group/source touch-target focus-visible:ring-ring text-muted-foreground relative inline-flex h-6 shrink-0 cursor-help items-center gap-0.5 rounded-full px-1 focus-visible:ring-2 focus-visible:outline-none",
        className,
      )}
    >
      <Glyphs kind={kind} />
      <span
        aria-hidden="true"
        className="bg-foreground text-background shadow-raised pointer-events-none invisible absolute right-0 bottom-full z-20 mb-1 rounded-md px-2 py-1 text-xs whitespace-nowrap opacity-0 transition-opacity duration-150 group-hover/source:visible group-hover/source:opacity-100 group-focus/source:visible group-focus/source:opacity-100"
      >
        {text[kind]}
      </span>
    </button>
  );
}

/**
 * Одна строка расшифровки значков. 14 px, а не 12: при 12 px черта в кыргызской «ө» тоньше
 * пикселя, и «өлчөндү» читалось как «елчөндү» (проверка владельца 07.12.2026).
 */
export function SourceLegend({ kinds }: { kinds: readonly SourceKind[] }) {
  return (
    <p className="text-muted-foreground flex flex-wrap gap-x-4 gap-y-1 text-sm">
      {kinds.map((kind) => (
        <span key={kind} className="inline-flex items-center gap-1">
          <Glyphs kind={kind} />
          {text[kind]}
        </span>
      ))}
    </p>
  );
}

function Glyphs({ kind }: { kind: SourceKind }) {
  return ICONS[kind].map((Icon, index) => (
    <Icon key={index} className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
  ));
}
