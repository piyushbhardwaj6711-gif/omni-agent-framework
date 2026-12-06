import { useEffect, useRef } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import SuccessCheck from './SuccessCheck';

interface MilestoneToastProps {
  open: boolean;
  title: string;
  description?: string;
  onClose: () => void;
  /** Auto-dismiss delay in milliseconds. */
  duration?: number;
}

/**
 * Small, restrained milestone confirmation. Announced politely so a
 * screen reader still receives the state change behind the animation.
 */
export default function MilestoneToast({
  open,
  title,
  description,
  onClose,
  duration = 3200,
}: MilestoneToastProps) {
  const closeRef = useRef(onClose);

  useEffect(() => {
    closeRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    if (!open) return;
    const timer = window.setTimeout(() => closeRef.current(), duration);
    return () => window.clearTimeout(timer);
  }, [open, duration]);

  return (
    <div
      aria-live="polite"
      aria-atomic="true"
      className="pointer-events-none fixed inset-x-0 top-20 z-[60] flex justify-center px-4"
    >
      <AnimatePresence>
        {open && (
          <motion.div
            role="status"
            initial={{ opacity: 0, y: -10, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -8, scale: 0.99 }}
            transition={{ duration: 0.24, ease: [0.22, 1, 0.36, 1] }}
            className="pointer-events-auto flex items-center gap-3 rounded-xl border border-bronze bg-canvas-raised px-4 py-2.5 shadow-card"
          >
            <span className="ring-pulse flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-brand-500/40 bg-brand-100 text-brand-700">
              <SuccessCheck className="h-4 w-4" />
            </span>
            <span className="min-w-0">
              <span className="block text-sm font-semibold text-ivory">
                {title}
              </span>
              {description && (
                <span className="block text-[11px] text-ivory-muted">
                  {description}
                </span>
              )}
            </span>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
