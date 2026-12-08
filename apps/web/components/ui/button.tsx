"use client";

import { motion, type HTMLMotionProps } from "framer-motion";
import type { ReactNode } from "react";

import { Spinner } from "@/components/ui/spinner";
import { cn } from "@/lib/utils";

type ButtonVariant = "primary" | "secondary" | "ghost" | "danger" | "ai";
type ButtonSize = "sm" | "md" | "icon";

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary: "shine cta hover:shadow-glow",
  secondary: "bg-muted text-foreground shadow-card hover:text-primary hover:shadow-raised",
  ghost: "text-muted-foreground hover:bg-muted hover:text-foreground",
  // Необратимое действие: мягкая красная подложка (читается в обеих темах).
  danger: "bg-danger/10 text-danger hover:bg-danger/15",
  // Действия ИИ-тренера: «Спросить тренера», «Исправить с тренером».
  ai: "ai-action text-foreground",
};

const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: "h-10 px-3 text-sm md:h-9",
  md: "h-11 px-5 text-sm",
  icon: "h-10 w-10",
};

export interface ButtonProps extends Omit<HTMLMotionProps<"button">, "children"> {
  children?: ReactNode;
  variant?: ButtonVariant;
  size?: ButtonSize;
  /** Идёт запрос: спиннер перед текстом, кнопка заблокирована (двойное нажатие невозможно). */
  loading?: boolean;
}

export function Button({
  variant = "primary",
  size = "md",
  type = "button",
  loading = false,
  disabled,
  className,
  children,
  ...props
}: ButtonProps) {
  return (
    <motion.button
      type={type}
      // Единая тактильная физика (полировка 01.12.2026): подъём на 1 px при наведении и
      // сжатие при нажатии; CSS-сдвиги в вариантах убраны — framer-motion и CSS не спорят.
      whileHover={{ y: -1 }}
      whileTap={{ scale: 0.97 }}
      transition={{ type: "spring", stiffness: 600, damping: 30 }}
      className={cn(
        "rounded-control inline-flex cursor-pointer items-center justify-center gap-2 font-medium transition-[box-shadow,background-color,color,opacity] duration-200 ease-out",
        "focus-visible:ring-ring focus-visible:ring-offset-background focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:outline-none",
        "disabled:pointer-events-none disabled:opacity-50 aria-busy:opacity-80",
        VARIANT_CLASSES[variant],
        SIZE_CLASSES[size],
        className,
      )}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      {...props}
    >
      {loading ? <Spinner /> : null}
      {children}
    </motion.button>
  );
}
