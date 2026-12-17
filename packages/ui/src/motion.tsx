"use client";

import { MotionConfig, motion } from "motion/react";
import type { ReactNode } from "react";

import { DURATION, EASE_SOFT } from "./motion-tokens";

/**
 * Movement with motion (MIT, motion.dev). Durations stay within 150–250 ms and every
 * animation follows the person's reduced-motion setting (`reducedMotion="user"`).
 */
/** Put once around the app so every motion component respects reduced motion. */
export function MotionProvider({ children }: { children: ReactNode }) {
  return <MotionConfig reducedMotion="user">{children}</MotionConfig>;
}

/** Content that fades and rises a few pixels into place, e.g. a page's body on arrival. */
export function FadeIn({
  children,
  className,
  delay = 0,
}: {
  children: ReactNode;
  className?: string;
  delay?: number;
}) {
  return (
    <motion.div
      className={className}
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: DURATION.slow, ease: EASE_SOFT, delay }}
    >
      {children}
    </motion.div>
  );
}
