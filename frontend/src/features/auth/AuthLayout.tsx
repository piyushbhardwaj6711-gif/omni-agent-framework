import type { ReactNode } from 'react';
import { motion } from 'framer-motion';
import PondoMark from '../../shared/components/PondoMark';

interface AuthLayoutProps {
  children: ReactNode;
  /** Optional supporting line shown under the card. */
  footerNote?: string;
}

/**
 * Full-screen shell for the login and first-run setup screens. Reuses the
 * workspace's cream / gold identity without any new visual language.
 */
export default function AuthLayout({ children, footerNote }: AuthLayoutProps) {
  return (
    <div className="relative min-h-screen supports-[height:100dvh]:min-h-dvh bg-canvas font-sans flex flex-col overflow-x-hidden overflow-y-auto">
      {/* Ambient warm background, matching the app shell */}
      <div aria-hidden className="pointer-events-none absolute inset-0 overflow-hidden">
        <div className="absolute -top-48 -right-32 w-[620px] h-[620px] rounded-full bg-[radial-gradient(circle,rgba(217,162,74,0.18),transparent_65%)] blur-3xl" />
        <div className="absolute top-1/3 -left-48 w-[560px] h-[560px] rounded-full bg-[radial-gradient(circle,rgba(234,190,140,0.14),transparent_65%)] blur-3xl" />
        <div className="absolute -bottom-64 right-1/4 w-[680px] h-[680px] rounded-full bg-[radial-gradient(circle,rgba(217,162,74,0.10),transparent_65%)] blur-3xl" />
      </div>

      <header className="relative z-10 px-6 sm:px-10 pt-7">
        <div className="flex items-center gap-2.5">
          <PondoMark size="sm" />
          <span className="text-xl font-bold tracking-tight text-ivory">
            PONDO
          </span>
        </div>
      </header>

      <main className="relative z-10 flex-1 flex items-center justify-center px-4 py-10 sm:py-14">
        <motion.div
          initial={{ opacity: 0, y: 14 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.35, ease: 'easeOut' }}
          className="w-full max-w-[430px]"
        >
          <div className="rounded-3xl border border-bronze bg-canvas-overlay/95 backdrop-blur shadow-card p-6 sm:p-8">
            {children}
          </div>
          {footerNote && (
            <p className="mt-5 text-center text-[11px] leading-relaxed text-ivory-faint">
              {footerNote}
            </p>
          )}
        </motion.div>
      </main>

      <footer className="relative z-10 px-6 pb-6 text-center text-[11px] text-ivory-faint">
        Private workspace · Sessions rotate automatically
      </footer>
    </div>
  );
}
