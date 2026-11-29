"use client";

import { motion, type HTMLMotionProps, type Variants } from "framer-motion";

/**
 * Общие движения на framer-motion (решение владельца 29.11.2026): появление при прокрутке один
 * раз и каскад пунктов списка. «Меньше движения» в системе выключает их (MotionConfig
 * reducedMotion="user" в Providers). Длительности сверяет tests/motion.test.ts.
 */
export const REVEAL_SECONDS = 0.45;
export const STAGGER_SECONDS = 0.06;
const EASE_OUT = [0.16, 1, 0.3, 1] as const;

const appear: Variants = {
  hidden: { opacity: 0, y: 16 },
  shown: { opacity: 1, y: 0, transition: { duration: REVEAL_SECONDS, ease: EASE_OUT } },
};

const cascade: Variants = {
  hidden: {},
  shown: { transition: { staggerChildren: STAGGER_SECONDS } },
};

/** Блок ниже первого экрана: появляется, когда доходит прокрутка, и только один раз. */
export function Reveal(props: HTMLMotionProps<"div">) {
  return (
    <motion.div
      variants={appear}
      initial="hidden"
      whileInView="shown"
      viewport={{ once: true, margin: "-40px" }}
      {...props}
    />
  );
}

/** Список, пункты которого выезжают друг за другом (шаг 0,06 с). */
export function StaggerList({ as = "ul", ...props }: HTMLMotionProps<"ul"> & { as?: "ul" | "ol" }) {
  const Tag = as === "ol" ? motion.ol : motion.ul;
  return (
    <Tag
      variants={cascade}
      initial="hidden"
      whileInView="shown"
      viewport={{ once: true }}
      {...(props as HTMLMotionProps<"ol">)}
    />
  );
}

export function StaggerItem(props: HTMLMotionProps<"li">) {
  return <motion.li variants={appear} {...props} />;
}

/** То же для групп из div (варианты ответа онбординга). */
export function StaggerGroup(props: HTMLMotionProps<"div">) {
  return <motion.div variants={cascade} initial="hidden" animate="shown" {...props} />;
}

export function StaggerGroupItem(props: HTMLMotionProps<"div">) {
  return <motion.div variants={appear} {...props} />;
}
