"use client";

import { motion } from "framer-motion";
import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * Общее модальное окно (полировка 01.12.2026): подложка проявляется, окно появляется с лёгким
 * увеличением 0,97 → 1, на телефоне (до 640 px) выезжает снизу — и так же плавно уходит.
 * Плавное закрытие работает, когда место вызова обёрнуто в <AnimatePresence>:
 *   <AnimatePresence>{open ? <Modal …/> : null}</AnimatePresence>
 * «Меньше движения» в системе гасит сдвиги (MotionConfig reducedMotion="user" в Providers).
 */
export const MODAL_SECONDS = 0.2;
const EASE_OUT = [0.16, 1, 0.3, 1] as const;

const NARROW_QUERY = "(max-width: 639px)";

function matchesNarrow(): boolean {
  return typeof window !== "undefined" && typeof window.matchMedia === "function"
    ? window.matchMedia(NARROW_QUERY).matches
    : false;
}

/**
 * Ширина экрана — сразу при первой отрисовке. До 08.12.2026 значение было false до эффекта:
 * на телефоне окно начинало анимацию «из прозрачности», затем цель анимации менялась на
 * «выезд снизу» без opacity, и окно оставалось невидимым поверх тёмной подложки
 * («Запланировать» в календаре давало тёмный экран).
 */
function useNarrow(): boolean {
  const [narrow, setNarrow] = useState(matchesNarrow);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const query = window.matchMedia(NARROW_QUERY);
    const update = () => setNarrow(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  return narrow;
}

// Открытые окна (их может быть два: окно и подтверждение поверх): прокрутка страницы под
// ними выключена, пока открыто хотя бы одно.
let openModals = 0;
let savedOverflow = "";

function useScrollLock(): void {
  useEffect(() => {
    if (openModals === 0) {
      savedOverflow = document.body.style.overflow;
      document.body.style.overflow = "hidden";
    }
    openModals += 1;
    return () => {
      openModals -= 1;
      if (openModals === 0) document.body.style.overflow = savedOverflow;
    };
  }, []);
}

export function Modal({
  onClose,
  labelledBy,
  describedBy,
  sheet = false,
  className,
  zIndex = "z-50",
  children,
}: {
  onClose: () => void;
  labelledBy: string;
  describedBy?: string;
  /** Нижний лист на телефоне (окно прижато к низу и выезжает снизу). */
  sheet?: boolean;
  className?: string;
  zIndex?: "z-50" | "z-[60]";
  children: ReactNode;
}) {
  const narrow = useNarrow();
  const fromBottom = sheet && narrow;
  const dialogRef = useRef<HTMLDivElement>(null);
  useScrollLock();

  // Фокус в окно: Escape и Tab работают сразу, без клика внутри. Поле с autoFocus — главнее.
  useEffect(() => {
    const dialog = dialogRef.current;
    if (dialog && !dialog.contains(document.activeElement)) dialog.focus({ preventScroll: true });
  }, []);

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === "Escape") {
      event.stopPropagation();
      onClose();
    }
  }

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: MODAL_SECONDS }}
      className={cn(
        "bg-overlay fixed inset-0 flex justify-center backdrop-blur-sm",
        zIndex,
        sheet ? "items-end sm:items-center sm:p-4" : "items-center p-4",
      )}
      onClick={onClose}
    >
      <motion.div
        ref={dialogRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby={labelledBy}
        aria-describedby={describedBy}
        onKeyDown={onKeyDown}
        onClick={(event) => event.stopPropagation()}
        // Одинаковый набор свойств в обоих режимах: смена режима не оставит окно прозрачным.
        initial={
          fromBottom ? { opacity: 1, scale: 1, y: "100%" } : { opacity: 0, scale: 0.97, y: 8 }
        }
        animate={{ opacity: 1, scale: 1, y: 0 }}
        exit={fromBottom ? { opacity: 1, scale: 1, y: "100%" } : { opacity: 0, scale: 0.97, y: 8 }}
        transition={{ duration: fromBottom ? 0.28 : MODAL_SECONDS, ease: EASE_OUT }}
        className={cn("surface shadow-overlay w-full outline-none", className)}
      >
        {children}
      </motion.div>
    </motion.div>
  );
}
