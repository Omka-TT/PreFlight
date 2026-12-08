import { NextResponse } from "next/server";

/**
 * Переход на свой путь с относительным адресом в Location: браузер достраивает его от адреса,
 * на котором он сейчас (https://preflight-ai.site, http://localhost:3000).
 *
 * Абсолютный адрес от request.url собирать нельзя: на сервере Next.js стоит за Caddy и видит
 * свой адрес внутри контейнера (HOSTNAME=0.0.0.0, PORT=3000), поэтому после входа через Google
 * браузер уходил на https://0.0.0.0:3000/home (найдено на проде 07.12.2026).
 * path — только свой путь (safeNext или константа): «//…» и полные адреса не принимаются.
 */
export function redirectToPath(path: string): NextResponse {
  if (!path.startsWith("/") || path.startsWith("//") || path.includes("\\")) {
    throw new Error("redirectToPath: только свой путь");
  }
  return new NextResponse(null, { status: 307, headers: { Location: path } });
}
