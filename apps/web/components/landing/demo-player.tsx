"use client";

import { useEffect, useRef, useState } from "react";

import { getMessages } from "@/lib/i18n";
import { formatTimecode } from "@/lib/review-query";
import { cn } from "@/lib/utils";

/** Свой ролик владельца для лендинга; нет файла — показывается сцена ниже. */
export const DEMO_VIDEO_SRC = "/videos/demo-reels.mp4";
export const DEMO_DURATION = 32;

const text = getMessages().landing.mock;
type Moment = (typeof text.advice)[number];

// Высоты полос звуковой волны (в долях): тише на паузе, громче на призыве.
const WAVE: Record<"low" | "flat" | "high", number[]> = {
  low: [0.35, 0.55, 0.4, 0.6, 0.45, 0.5, 0.3, 0.5, 0.4],
  flat: [0.08, 0.1, 0.08, 0.12, 0.08, 0.1, 0.08, 0.1, 0.08],
  high: [0.6, 0.95, 0.7, 1, 0.8, 0.9, 0.65, 0.85, 0.7],
};

/**
 * Вертикальный плеер примера отчёта. Если в public/videos лежит demo-reels.mp4 — играет он
 * (без звука, по кругу) и перематывается к выбранному таймкоду. Иначе — стилизованная сцена:
 * спикер, субтитры и звуковая волна меняются вместе с таймкодом.
 */
export function DemoPlayer({ active }: { active: number }) {
  const moment = text.advice[active] ?? text.advice[0];
  const videoRef = useRef<HTMLVideoElement>(null);
  const [video, setVideo] = useState<"loading" | "ready" | "failed">("loading");
  const sec = moment?.sec ?? 0;

  useEffect(() => {
    const element = videoRef.current;
    if (video !== "ready" || !element) return;
    element.currentTime = sec;
    void element.play().catch(() => undefined);
  }, [sec, video]);

  if (!moment) return null;
  const position = (sec / DEMO_DURATION) * 100;

  return (
    <div className="from-cta-from/40 to-cta-to/30 relative aspect-[9/16] overflow-hidden rounded-xl bg-gradient-to-br">
      {video !== "failed" ? (
        <video
          ref={videoRef}
          src={DEMO_VIDEO_SRC}
          muted
          loop
          playsInline
          autoPlay
          preload="metadata"
          aria-hidden="true"
          onLoadedData={() => setVideo("ready")}
          onError={() => setVideo("failed")}
          className={cn(
            "absolute inset-0 h-full w-full object-cover transition-opacity duration-300",
            video === "ready" ? "opacity-100" : "opacity-0",
          )}
        />
      ) : null}

      {video !== "ready" ? <Scene moment={moment} /> : null}

      {/* Что ИИ заметил в этот момент — поверх и сцены, и настоящего ролика. */}
      <p
        key={`note-${sec}`}
        className="animate-rise-in bg-background/70 text-on-video absolute inset-x-2 top-2 rounded-lg px-2 py-1.5 text-[0.7rem] leading-snug font-medium backdrop-blur"
      >
        {moment.scene}
      </p>

      <div className="absolute inset-x-3 bottom-3">
        <p className="text-on-video mb-2 text-xs font-medium tabular-nums">
          {formatTimecode(sec)} / {formatTimecode(DEMO_DURATION)}
        </p>
        <div className="bg-background/50 relative h-1.5 rounded-full">
          <div
            className="bg-primary absolute inset-y-0 left-0 rounded-full transition-[width] duration-300 ease-out"
            style={{ width: `${position}%` }}
          />
          {text.advice.map((item, index) => (
            <span
              key={item.sec}
              aria-hidden="true"
              className={cn(
                "absolute top-1/2 h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 transition-transform duration-200",
                index === active
                  ? "bg-warning border-on-video scale-125"
                  : "bg-warning/70 border-transparent",
              )}
              style={{ left: `${(item.sec / DEMO_DURATION) * 100}%` }}
            />
          ))}
        </div>
      </div>
    </div>
  );
}

/** Сцена без видеофайла: спикер в кадре, субтитры по центру, звуковая волна. */
function Scene({ moment }: { moment: Moment }) {
  const loud = moment.wave === "high";
  return (
    <div role="img" aria-label={text.sceneLabel} className="absolute inset-0">
      {/* Фон кадра: мягкий свет за спикером. */}
      <div className="landing-glow absolute inset-0 opacity-80" aria-hidden="true" />
      {/* Спикер: голова и плечи. На призыве чуть ближе к камере, на паузе — дальше. */}
      <div
        aria-hidden="true"
        className={cn(
          "absolute inset-0 origin-bottom transition-transform duration-500 ease-out",
          loud ? "scale-110" : moment.wave === "flat" ? "scale-95" : "scale-100",
        )}
      >
        <div className="from-on-video/45 to-on-video/15 absolute top-[24%] left-1/2 aspect-square w-[36%] -translate-x-1/2 rounded-full bg-gradient-to-b" />
        <div className="from-on-video/35 to-on-video/5 absolute bottom-0 left-1/2 h-[40%] w-[86%] -translate-x-1/2 rounded-t-[48%] bg-gradient-to-b" />
      </div>

      {/* Субтитры по центру — меняются с таймкодом. */}
      <p
        key={`caption-${moment.sec}`}
        className="animate-rise-in absolute inset-x-3 top-[58%] text-center text-sm leading-tight font-extrabold tracking-tight uppercase"
      >
        <span className="bg-background/75 text-on-video box-decoration-clone rounded px-1.5 py-0.5">
          {moment.caption}
        </span>
      </p>

      {/* Звуковая волна: высота полос зависит от момента; на паузе почти ровная. */}
      <div
        aria-hidden="true"
        className="absolute inset-x-6 bottom-14 flex h-8 items-end justify-center gap-1"
      >
        {(WAVE[moment.wave as keyof typeof WAVE] ?? WAVE.low).map((height, index) => (
          <span
            key={index}
            className={cn(
              "w-1.5 origin-bottom rounded-full transition-[height] duration-300 ease-out",
              moment.wave === "flat" ? "bg-on-video/40" : "bg-primary animate-wave",
            )}
            style={{ height: `${height * 100}%`, animationDelay: `${index * 90}ms` }}
          />
        ))}
      </div>
    </div>
  );
}
