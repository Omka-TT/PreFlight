/** Формат кадра ролика для плеера: ширина / высота и вид (вертикальный, квадратный, горизонтальный). */

export type FrameShape = "vertical" | "square" | "horizontal";

// Как на бэкенде (config/pipeline.yaml, square_tolerance): 1 ± 0,1 — квадрат.
const SQUARE_TOLERANCE = 0.1;
const VERTICAL_RATIO = 9 / 16;

export function frameShape(ratio: number): FrameShape {
  if (Math.abs(ratio - 1) <= SQUARE_TOLERANCE) return "square";
  return ratio < 1 ? "vertical" : "horizontal";
}

/** Отношение сторон из измерения отчёта «1920×1080, …»; нет числа — null. */
export function ratioFromResolution(value: string | null | undefined): number | null {
  const match = /(\d+)\s*[×x]\s*(\d+)/.exec(value ?? "");
  if (!match) return null;
  const width = Number(match[1]);
  const height = Number(match[2]);
  return width > 0 && height > 0 ? width / height : null;
}

/** Отношение сторон, пока метаданные ролика не пришли: из отчёта, иначе вертикальное. */
export function initialRatio(measured: { key: string; value: string }[]): number {
  const resolution = measured.find((item) => item.key === "resolution");
  return ratioFromResolution(resolution?.value) ?? VERTICAL_RATIO;
}
