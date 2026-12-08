"use client";

import { AnimatePresence, motion } from "framer-motion";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
  type RefObject,
} from "react";
import { createPortal } from "react-dom";

import { MENU_MOTION } from "@/components/locale-switcher";
import { cn } from "@/lib/utils";

/** Отступ панели от краёв экрана и от поля. */
const EDGE = 8;
const GAP = 6;

interface Position {
  top: number;
  left: number;
  width: number;
  above: boolean;
}

/**
 * Где показать панель: под полем (не хватает места — над ним), по ширине поля или своей
 * ширине, но не за краями экрана. Чистая функция — проверяется тестом на 375 px.
 */
export function placePanel(
  anchor: { top: number; bottom: number; left: number; width: number },
  panel: { width: number; height: number },
  viewport: { width: number; height: number },
  matchWidth: boolean,
): Position {
  const width = Math.min(
    matchWidth ? Math.max(anchor.width, panel.width) : panel.width,
    viewport.width - EDGE * 2,
  );
  const left = Math.min(Math.max(anchor.left, EDGE), viewport.width - width - EDGE);
  const below = viewport.height - anchor.bottom - GAP - EDGE;
  const above = panel.height > below && anchor.top - GAP - EDGE > below;
  const top = above ? Math.max(anchor.top - GAP - panel.height, EDGE) : anchor.bottom + GAP;
  return { top, left, width, above };
}

/**
 * Всплывающая панель выбора (список, календарь, время) в едином стиле `popover` (матовое
 * стекло, как меню языка). Рисуется в document.body поверх окон (z-[70]): иначе её обрезала бы
 * прокрутка модального окна. Закрывается по клику вне поля и панели и по Escape (Escape не
 * закрывает окно под ней).
 */
export function FloatingPanel({
  open,
  anchorRef,
  onClose,
  matchWidth = false,
  className,
  children,
  id,
  role,
  label,
}: {
  open: boolean;
  anchorRef: RefObject<HTMLElement | null>;
  onClose: () => void;
  matchWidth?: boolean;
  className?: string;
  children: ReactNode;
  id?: string;
  role?: string;
  label?: string;
}) {
  const panelRef = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState<Position | null>(null);

  const update = useCallback(() => {
    const anchor = anchorRef.current?.getBoundingClientRect();
    const panel = panelRef.current;
    if (!anchor || !panel) return;
    setPosition(
      placePanel(
        anchor,
        { width: panel.offsetWidth, height: panel.offsetHeight },
        { width: window.innerWidth, height: window.innerHeight },
        matchWidth,
      ),
    );
  }, [anchorRef, matchWidth]);

  useLayoutEffect(() => {
    // Закрытая панель не рисуется; при открытии место считается до первой отрисовки.
    if (open) update();
  }, [open, update]);

  useEffect(() => {
    if (!open) return;
    function onPointer(event: PointerEvent) {
      const target = event.target as Node;
      if (panelRef.current?.contains(target) || anchorRef.current?.contains(target)) return;
      onClose();
    }
    document.addEventListener("pointerdown", onPointer);
    window.addEventListener("resize", update);
    window.addEventListener("scroll", update, true);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      window.removeEventListener("resize", update);
      window.removeEventListener("scroll", update, true);
    };
  }, [open, onClose, anchorRef, update]);

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      onClose();
      anchorRef.current?.focus();
    }
  }

  if (typeof document === "undefined") return null;
  return createPortal(
    <AnimatePresence>
      {open ? (
        <motion.div
          key="panel"
          ref={panelRef}
          id={id}
          role={role}
          aria-label={label}
          onKeyDown={onKeyDown}
          {...MENU_MOTION}
          style={
            position
              ? {
                  top: position.top,
                  left: position.left,
                  width: matchWidth ? position.width : undefined,
                  maxWidth: `calc(100vw - ${EDGE * 2}px)`,
                }
              : { top: 0, left: 0, visibility: "hidden" }
          }
          className={cn(
            "popover fixed z-[70] p-1",
            position?.above ? "origin-bottom" : "origin-top",
            className,
          )}
        >
          {children}
        </motion.div>
      ) : null}
    </AnimatePresence>,
    document.body,
  );
}

/** Общий вид поля-кнопки, открывающей панель (как Input). */
export const FIELD_CLASS =
  "rounded-control border-border bg-card text-card-foreground hover:border-input flex h-11 w-full cursor-pointer items-center gap-2 border px-3 text-left text-sm transition-[border-color,box-shadow] duration-200 focus-visible:border-primary focus-visible:ring-primary/15 focus-visible:ring-4 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-50";
