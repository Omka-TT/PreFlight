"use client";

import { MessageCircle, X } from "lucide-react";
import { useEffect } from "react";

import type { Ref } from "react";

import { CoachChat, type CoachChatHandle } from "@/components/coach/coach-chat";
import { Button } from "@/components/ui/button";
import { getMessages } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const text = getMessages().coach;

interface CoachPanelProps {
  open: boolean;
  projectId: string;
  chatRef: Ref<CoachChatHandle>;
  /** Есть две проверенные версии: показать быструю кнопку сравнения. */
  canCompare: boolean;
  onClose: () => void;
  onSeek: (seconds: number) => void;
  onAdvice: (adviceId: string) => void;
}

/** Панель тренера справа (на телефоне — на весь экран). Чат не размонтируется при закрытии:
 * история и начатый ответ сохраняются. */
export function CoachPanel({
  open,
  projectId,
  chatRef,
  canCompare,
  onClose,
  onSeek,
  onAdvice,
}: CoachPanelProps) {
  useEffect(() => {
    if (!open) return;
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  return (
    <aside
      aria-label={text.title}
      aria-hidden={!open}
      inert={!open}
      className={cn(
        "bg-card/90 fixed inset-0 z-50 backdrop-blur-xl flex flex-col pb-[env(safe-area-inset-bottom)] transition-transform duration-200 ease-out sm:inset-y-0 sm:right-0 sm:left-auto sm:w-[420px]",
        open ? "shadow-overlay translate-x-0" : "pointer-events-none translate-x-full",
      )}
    >
      <header className="border-border flex items-center justify-between border-b px-4 py-3">
        <h2 className="flex items-center gap-2 font-semibold">
          <MessageCircle className="text-primary h-5 w-5" aria-hidden="true" />
          {text.title}
        </h2>
        <Button
          variant="ghost"
          size="icon"
          aria-label={text.close}
          title={text.close}
          onClick={onClose}
        >
          <X className="h-4 w-4" aria-hidden="true" />
        </Button>
      </header>
      <CoachChat
        ref={chatRef}
        className="flex-1"
        projectId={projectId}
        canCompare={canCompare}
        onSeek={onSeek}
        onAdvice={onAdvice}
      />
    </aside>
  );
}
