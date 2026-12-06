import { useEffect, useRef, useState } from 'react';

function prefersReducedMotion(): boolean {
  return (
    typeof window !== 'undefined' &&
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches
  );
}

function easeOutCubic(t: number): number {
  return 1 - Math.pow(1 - t, 3);
}

interface CountUpOptions {
  /** Starts the animation only when the element is visible. */
  enabled?: boolean;
  duration?: number;
  decimals?: number;
}

/**
 * requestAnimationFrame count-up that runs once per mounted value.
 * Reduced-motion users get the final number immediately.
 */
export function useCountUp(
  target: number,
  { enabled = true, duration = 900, decimals = 0 }: CountUpOptions = {},
) {
  const reduceMotion = prefersReducedMotion();
  const [value, setValue] = useState(reduceMotion ? target : 0);
  const frame = useRef<number | undefined>(undefined);
  const hasPlayed = useRef(false);

  useEffect(() => {
    if (!enabled) return;

    if (hasPlayed.current) {
      setValue(target);
      return;
    }
    hasPlayed.current = true;

    if (prefersReducedMotion() || duration <= 0) {
      setValue(target);
      return;
    }

    const start = performance.now();
    const tick = (now: number) => {
      const progress = Math.min(1, (now - start) / duration);
      const next = target * easeOutCubic(progress);
      setValue(Number(next.toFixed(decimals)));
      if (progress < 1) {
        frame.current = requestAnimationFrame(tick);
      } else {
        setValue(target);
      }
    };

    frame.current = requestAnimationFrame(tick);
    return () => {
      if (frame.current !== undefined) cancelAnimationFrame(frame.current);
    };
  }, [enabled, target, duration, decimals]);

  return value;
}
