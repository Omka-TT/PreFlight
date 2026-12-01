"use client";

import { motion } from "framer-motion";
import { useEffect, useState, type KeyboardEvent, type ReactNode } from "react";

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

function useNarrow(): boolean {
  const [narrow, setNarrow] = useState(false);
  useEffect(() => {
    const query = window.matchMedia("(max-width: 639px)");
    const update = () => setNarrow(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  return narrow;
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
        role="dialog"
        aria-modal="true"
        aria-labelledby={labelledBy}
        aria-describedby={describedBy}
        onKeyDown={onKeyDown}
        onClick={(event) => event.stopPropagation()}
        initial={fromBottom ? { y: "100%" } : { opacity: 0, scale: 0.97, y: 8 }}
        animate={fromBottom ? { y: 0 } : { opacity: 1, scale: 1, y: 0 }}
        exit={fromBottom ? { y: "100%" } : { opacity: 0, scale: 0.97, y: 8 }}
        transition={{ duration: fromBottom ? 0.28 : MODAL_SECONDS, ease: EASE_OUT }}
        className={cn("surface shadow-overlay w-full", className)}
      >
        {children}
      </motion.div>
    </motion.div>
  );
}
