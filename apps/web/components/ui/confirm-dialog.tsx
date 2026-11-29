"use client";

import { useId, type KeyboardEvent } from "react";

import { Button } from "@/components/ui/button";
import { getMessages } from "@/lib/i18n";

interface ConfirmDialogProps {
  title: string;
  description: string;
  confirmLabel: string;
  confirmDisabled?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

/** Модальное подтверждение действия: Escape и «Отмена» закрывают, фокус на «Отмене». */
export function ConfirmDialog({
  title,
  description,
  confirmLabel,
  confirmDisabled = false,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  const titleId = useId();
  const descriptionId = useId();

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === "Escape") {
      event.stopPropagation();
      onCancel();
    }
  }

  return (
    <div
      className="animate-fade-in bg-overlay fixed inset-0 z-50 backdrop-blur-sm flex items-center justify-center p-4"
      onClick={onCancel}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descriptionId}
        onKeyDown={onKeyDown}
        onClick={(event) => event.stopPropagation()}
        className="surface animate-rise-in shadow-overlay w-full max-w-sm p-5"
      >
        <h2 id={titleId} className="text-lg font-semibold">
          {title}
        </h2>
        <p id={descriptionId} className="text-muted-foreground mt-2 text-sm">
          {description}
        </p>
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="ghost" autoFocus onClick={onCancel}>
            {getMessages().common.cancel}
          </Button>
          <Button disabled={confirmDisabled} onClick={onConfirm}>
            {confirmLabel}
          </Button>
        </div>
      </div>
    </div>
  );
}
