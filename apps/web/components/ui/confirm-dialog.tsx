"use client";

import { useId } from "react";

import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { getMessages } from "@/lib/i18n";

interface ConfirmDialogProps {
  title: string;
  description: string;
  confirmLabel: string;
  confirmDisabled?: boolean;
  /** Идёт действие: спиннер на кнопке подтверждения. */
  confirmLoading?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

/**
 * Модальное подтверждение действия: Escape и «Отмена» закрывают, фокус на «Отмене».
 * Плавное закрытие — если место вызова обёрнуто в <AnimatePresence> (см. Modal).
 */
export function ConfirmDialog({
  title,
  description,
  confirmLabel,
  confirmDisabled = false,
  confirmLoading = false,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  const titleId = useId();
  const descriptionId = useId();

  return (
    <Modal
      onClose={onCancel}
      labelledBy={titleId}
      describedBy={descriptionId}
      zIndex="z-[60]"
      className="max-w-sm p-5"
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
        <Button disabled={confirmDisabled} loading={confirmLoading} onClick={onConfirm}>
          {confirmLabel}
        </Button>
      </div>
    </Modal>
  );
}
