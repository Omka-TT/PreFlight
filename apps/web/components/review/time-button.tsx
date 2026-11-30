import { Play } from "lucide-react";

import { formatMessage, getMessages } from "@/lib/i18n";
import { splitTimecode } from "@/lib/report";
import { formatTimecode } from "@/lib/review-query";

const text = getMessages().review.report;

/** Переход к секунде; undefined — видео уже удалено, секунда остаётся обычным текстом. */
export type Seek = ((seconds: number) => void) | undefined;

function TimeButton({ seconds, onSeek }: { seconds: number; onSeek: Seek }) {
  const time = formatTimecode(seconds);
  if (!onSeek) {
    return <span className="font-medium tabular-nums">{time}</span>;
  }
  return (
    <button
      type="button"
      aria-label={formatMessage(text.seekTo, { time })}
      onClick={() => onSeek(seconds)}
      className="touch-target relative bg-primary/15 text-primary hover:bg-primary/25 focus-visible:ring-ring mx-0.5 inline-flex translate-y-px cursor-pointer items-center gap-1 rounded-full px-2 py-0.5 align-baseline text-xs font-semibold tabular-nums transition-colors duration-150 focus-visible:ring-2 focus-visible:outline-none"
    >
      <Play className="h-2.5 w-2.5 fill-current" aria-hidden="true" />
      {time}
    </button>
  );
}

/**
 * Текст, в котором секунда — кнопка; если её в тексте нет, она стоит после текста в скобках
 * (без видео — просто «(0:07)», а не висящее «0:07»).
 */
export function TimedText({
  text: source,
  seconds,
  onSeek,
}: {
  text: string;
  seconds: number | null;
  onSeek: Seek;
}) {
  if (seconds === null) return <>{source}</>;
  const parts = splitTimecode(source, seconds);
  const button = <TimeButton seconds={seconds} onSeek={onSeek} />;
  return parts ? (
    <>
      {parts.before}
      {button}
      {parts.after}
    </>
  ) : (
    <>
      {source} ({button})
    </>
  );
}
