"use client";

import { useLayoutEffect, useState } from "react";

import { prefersReducedMotion } from "@/lib/motion";

const DURATION_MS = 650;

/**
 * Число от нуля до target за 650 мс (как заполняется круг), если enabled. Сервер и браузер
 * без анимации показывают сразу target; при «меньше движения» — тоже сразу. Значение меняется
 * только в кадрах анимации; первый кадр (ноль) рисуется до первой отрисовки.
 */
export function useCountUp(target: number, enabled: boolean): number {
  const [animated, setAnimated] = useState<number | null>(null);
  useLayoutEffect(() => {
    if (!enabled || prefersReducedMotion()) return;
    let frame = 0;
    let start: number | null = null;
    const tick = (now: number) => {
      start ??= now;
      const progress = Math.min((now - start) / DURATION_MS, 1);
      // Плавное замедление к концу, как у заполнения круга.
      setAnimated(Math.round(target * (1 - (1 - progress) ** 3)));
      if (progress < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [target, enabled]);
  return animated ?? target;
}
