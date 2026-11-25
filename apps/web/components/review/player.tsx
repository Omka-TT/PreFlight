"use client";

import { useQuery } from "@tanstack/react-query";
import { VideoOff } from "lucide-react";
import { useState, type RefObject } from "react";

import { browserReviewDeps } from "@/components/review/deps";
import type { Seek } from "@/components/review/time-button";
import { Skeleton } from "@/components/ui/skeleton";
import type { ReportResponse } from "@/lib/api-types";
import { formatMessage, getMessages } from "@/lib/i18n";
import { formatTimecode, playbackQueryOptions, timelineMarkers } from "@/lib/review-query";
import { cn } from "@/lib/utils";

const text = getMessages().review.report;

const dateTimeFormatter = new Intl.DateTimeFormat("ru-RU", {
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

  if (!data.source_available || (playback.isError && !playback.data)) {
    return (
      <div className="rounded-card bg-muted text-muted-foreground flex items-center gap-3 p-4 text-sm">
        <VideoOff className="h-5 w-5 shrink-0" aria-hidden="true" />
        {data.source_available ? text.videoError : text.videoGone}
      </div>
    );
  }
  return (
    <div className="space-y-3 max-lg:mx-auto max-lg:max-w-72">
      {playback.data ? (
        <video
          ref={videoRef}
          src={playback.data.url}
          controls
          playsInline
          preload="metadata"
          aria-label={text.videoLabel}
          onError={() => setBroken(true)}
          className="rounded-card bg-video shadow-card aspect-[9/16] w-full object-contain"
        />
      ) : (
        <Skeleton className="rounded-card aspect-[9/16] w-full" />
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
              title={`${formatTimecode(marker.seconds)} · ${marker.label}`}
              aria-label={formatMessage(text.seekTo, { time: formatTimecode(marker.seconds) })}
              onClick={() => onSeek?.(marker.seconds)}
              className={cn(
                "border-card focus-visible:ring-ring absolute top-1/2 h-4 w-4 -translate-x-1/2 -translate-y-1/2 cursor-pointer rounded-full border-2 focus-visible:ring-2 focus-visible:outline-none",
                marker.kind === "weakness" ? "bg-danger" : "bg-primary",
              )}
              style={{ left: `${marker.percent}%` }}
            />
          ))}
        </div>
      </div>
    </section>
  );
}
