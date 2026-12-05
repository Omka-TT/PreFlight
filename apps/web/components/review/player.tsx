"use client";

import { dateFormat } from "@/lib/format";
import { useQuery } from "@tanstack/react-query";
import { VideoOff } from "lucide-react";
import { useState, type RefObject } from "react";

import { browserReviewDeps } from "@/components/review/deps";
import type { Seek } from "@/components/review/time-button";
import { Skeleton } from "@/components/ui/skeleton";
import type { ReportResponse } from "@/lib/api-types";
import { frameShape, initialRatio } from "@/lib/aspect";
import { formatMessage, getMessages } from "@/lib/i18n";
import { formatTimecode, playbackQueryOptions, timelineMarkers } from "@/lib/review-query";
import { cn } from "@/lib/utils";

const text = getMessages().review.report;

const dateTimeFormatter = dateFormat({
  dateStyle: "medium",
  timeStyle: "short",
});

/** Ролик и отметки советов на его шкале. Видео удалено — короткая строка вместо пустой рамки. */
export function Player({
  projectId,
  data,
  videoRef,
  onSeek,
}: {
  projectId: string;
  data: ReportResponse;
  videoRef: RefObject<HTMLVideoElement | null>;
  onSeek: Seek;
}) {
  const playback = useQuery({
    ...playbackQueryOptions(projectId, browserReviewDeps, data.video_id),
    enabled: data.source_available,
  });
  const [broken, setBroken] = useState(false);
  // Формат кадра: сначала из отчёта (размер кадра), потом из самого ролика. Любой формат —
  // 9:16, 16:9, 4:3, 1:1 — вписывается целиком (object-contain), без обрезки.
  const [ratio, setRatio] = useState(() => initialRatio(data.report.measured));
  const shape = frameShape(ratio);

  if (!data.source_available || (playback.isError && !playback.data)) {
    return (
      <div className="rounded-card bg-muted text-muted-foreground flex items-center gap-3 p-4 text-sm">
        <VideoOff className="h-5 w-5 shrink-0" aria-hidden="true" />
        {data.source_available ? text.videoError : text.videoGone}
      </div>
    );
  }
  return (
    <div
      className={cn(
        "w-full space-y-3 max-lg:mx-auto",
        // Ширина колонки отчёта — по формату: вертикальный узкий, горизонтальный шире.
        shape === "vertical" && "max-sm:max-w-56 max-lg:max-w-72 lg:w-[280px]",
        shape === "square" && "max-sm:max-w-72 max-lg:max-w-80 lg:w-[320px]",
        shape === "horizontal" && "max-lg:max-w-xl lg:w-[400px]",
      )}
    >
      {playback.data ? (
        <video
          ref={videoRef}
          src={playback.data.url}
          controls
          playsInline
          preload="metadata"
          aria-label={text.videoLabel}
          onError={() => setBroken(true)}
          onLoadedMetadata={(event) => {
            const { videoWidth, videoHeight } = event.currentTarget;
            if (videoWidth > 0 && videoHeight > 0) setRatio(videoWidth / videoHeight);
          }}
          style={{ aspectRatio: ratio }}
          className="rounded-card bg-video shadow-card ring-border block max-h-[75vh] w-full object-contain ring-1"
        />
      ) : (
        <Skeleton className="rounded-card w-full" style={{ aspectRatio: ratio }} />
      )}
      {broken ? <p className="text-danger text-xs">{text.videoError}</p> : null}
      <Timeline data={data} onSeek={onSeek} />
      {data.source_delete_after ? (
        <p className="text-muted-foreground text-xs">
          {formatMessage(text.videoDeleteAt, {
            date: dateTimeFormatter.format(new Date(data.source_delete_after)),
          })}
        </p>
      ) : null}
    </div>
  );
}

function Timeline({ data, onSeek }: { data: ReportResponse; onSeek: Seek }) {
  const { advice, main_weakness: weakness } = data.report;
  const markers = timelineMarkers(advice, weakness, data.video_duration_sec);
  if (markers.length === 0) return null;
  return (
    <section aria-label={text.timeline}>
      <h2 className="text-muted-foreground text-xs font-medium">{text.timeline}</h2>
      {/* Поля по бокам: отметка у самого края не выходит за ролик. */}
      <div className="px-2">
        <div className="bg-muted relative mt-3 mb-2 h-2 rounded-full">
          {markers.map((marker) => (
            <button
              key={marker.id}
              type="button"
              aria-label={`${formatMessage(text.seekTo, { time: formatTimecode(marker.seconds) })}: ${marker.label}`}
              onClick={() => onSeek?.(marker.seconds)}
              className="group/marker touch-target focus-visible:ring-ring absolute top-1/2 flex h-6 w-6 -translate-x-1/2 -translate-y-1/2 cursor-pointer items-center justify-center rounded-full focus-visible:ring-2 focus-visible:outline-none"
              style={{ left: `${marker.percent}%` }}
            >
              <span
                aria-hidden="true"
                className={cn(
                  "border-card block h-4 w-4 rounded-full border-2 transition-transform duration-150 group-hover/marker:scale-125",
                  marker.kind === "weakness" ? "bg-danger" : "bg-primary",
                )}
              />
              <span
                aria-hidden="true"
                className={cn(
                  "bg-foreground text-background shadow-raised pointer-events-none invisible absolute bottom-full mb-1 rounded-md px-2 py-1 text-xs whitespace-nowrap opacity-0 transition-opacity duration-150 group-hover/marker:visible group-hover/marker:opacity-100 group-focus/marker:visible group-focus/marker:opacity-100",
                  // У краёв подсказка не уходит за ролик.
                  marker.percent < 25
                    ? "left-0"
                    : marker.percent > 75
                      ? "right-0"
                      : "left-1/2 -translate-x-1/2",
                )}
              >
                {formatTimecode(marker.seconds)} · {marker.label}
              </span>
            </button>
          ))}
        </div>
      </div>
    </section>
  );
}
