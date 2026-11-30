"use client";

import { motion, type HTMLMotionProps } from "framer-motion";

import { cn } from "@/lib/utils";

type ButtonVariant = "primary" | "secondary" | "ghost" | "danger" | "ai";
type ButtonSize = "sm" | "md" | "icon";

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary: "shine cta hover:-translate-y-0.5 hover:shadow-glow",
  secondary:
    "bg-muted text-foreground shadow-card hover:-translate-y-0.5 hover:text-primary hover:shadow-raised",
  ghost: "text-muted-foreground hover:bg-muted hover:text-foreground",
  // Необратимое действие: мягкая красная подложка (читается в обеих темах).
  danger: "bg-danger/10 text-danger hover:bg-danger/15 hover:-translate-y-px",
  // Действия ИИ-тренера: «Спросить тренера», «Исправить с тренером».
  ai: "ai-action text-foreground hover:-translate-y-0.5",
};

const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: "h-10 px-3 text-sm md:h-9",
  md: "h-11 px-5 text-sm",
  icon: "h-10 w-10",
};

export interface ButtonProps extends HTMLMotionProps<"button"> {
  variant?: ButtonVariant;
  size?: ButtonSize;
}

export function Button({
  variant = "primary",
  size = "md",
  type = "button",
  className,
  ...props
}: ButtonProps) {
  return (
    <motion.button
      type={type}
      whileTap={{ scale: 0.97 }}
      transition={{ type: "spring", stiffness: 600, damping: 30 }}
      className={cn(
        "rounded-control inline-flex cursor-pointer items-center justify-center gap-2 font-medium transition-[transform,box-shadow,background-color,color] duration-200 ease-out active:translate-y-0",
        "focus-visible:ring-ring focus-visible:ring-offset-background focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:outline-none",
        "disabled:pointer-events-none disabled:opacity-50",
        VARIANT_CLASSES[variant],
        SIZE_CLASSES[size],
        className,
      )}
      {...props}
    />
  );
}
