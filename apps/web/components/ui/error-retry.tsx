"use client";

import { CircleAlert, RotateCw } from "lucide-react";

import { Button } from "@/components/ui/button";
import { getMessages } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/**
 * Не загрузилось: понятный текст и «Повторить» вместо вечного ожидания. Пока идёт повтор —
 * спиннер на кнопке и она заблокирована.
 */
export function ErrorRetry({
  message,
  onRetry,
  retrying = false,
  className,
}: {
  message: string;
  onRetry: () => void;
  retrying?: boolean;
  className?: string;
}) {
  return (
    <div role="alert" className={cn("flex flex-wrap items-center gap-3", className)}>
      <p className="text-danger flex items-start gap-2 text-sm">
        <CircleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        {message}
      </p>
      <Button variant="secondary" size="sm" loading={retrying} onClick={onRetry}>
        {retrying ? null : <RotateCw className="h-4 w-4" aria-hidden="true" />}
        {getMessages().common.retry}
      </Button>
    </div>
  );
}
