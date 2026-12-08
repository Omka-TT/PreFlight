"use client";

import * as Sentry from "@sentry/nextjs";
import { useEffect } from "react";

import { currentLocale, getMessages } from "@/lib/i18n";

// Корневой layout при этой ошибке не отрисовывается: стили подключаются здесь.
import "./globals.css";

/** Сбой отрисовки всего приложения: отчёт в Sentry и экран с кнопкой «Обновить». */
export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  const text = getMessages().globalError;

  useEffect(() => {
    Sentry.captureException(error);
  }, [error]);

  return (
    <html lang={currentLocale()} className="dark">
      <body>
        <main className="flex min-h-screen flex-col items-center justify-center gap-4 p-6 text-center">
          <h1 className="text-2xl font-semibold">{text.title}</h1>
          <p className="text-muted-foreground max-w-md text-sm">{text.description}</p>
          <button
            type="button"
            onClick={reset}
            className="cta rounded-control h-10 px-5 text-sm font-semibold"
          >
            {text.retry}
          </button>
        </main>
      </body>
    </html>
  );
}
