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
      className="text-primary focus-visible:ring-ring cursor-pointer rounded font-medium tabular-nums underline decoration-1 underline-offset-2 hover:decoration-2 focus-visible:ring-2 focus-visible:outline-none"
    >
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
