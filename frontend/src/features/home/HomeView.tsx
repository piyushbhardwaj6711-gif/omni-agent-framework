import { useState } from 'react';
import { motion } from 'framer-motion';
import {
  ArrowUp,
  ArrowRight,
  Sparkles,
  BarChart3,
  Bot,
  Users,
  Plug,
  type LucideIcon,
} from 'lucide-react';
import PondoMark from '../../shared/components/PondoMark';
import ComposerActions from '../../shared/components/ComposerActions';
import type { View } from '../../shared/components/Sidebar';
import { getGreetingName } from '../../shared/constants';
import { useAuth } from '../auth/AuthProvider';

interface HomeViewProps {
  /** Sends a prompt into the PONDO AI conversation (existing chat pipeline). */
  onAsk: (prompt: string) => void;
  /** Navigates to builder surfaces from the composer action menu. */
  onNavigate: (view: View) => void;
}

const SUGGESTED_PROMPT = 'Why did my bookings decrease last week?';

interface FeatureCard {
  view: View;
  title: string;
  description: string;
  icon: LucideIcon;
}

const FEATURE_CARDS: FeatureCard[] = [
  {
    view: 'analytics',
    title: 'View Analytics',
    description: 'Track your growth.',
    icon: BarChart3,
  },
  {
    view: 'agents',
    title: 'Build AI Agents',
    description: 'Automate your work.',
    icon: Bot,
  },
  {
    view: 'leads',
    title: 'Manage Leads',
    description: 'Nurture every buyer.',
    icon: Users,
  },
  {
    view: 'connectors',
    title: 'Connect Tools',
    description: 'WhatsApp, email & more.',
    icon: Plug,
  },
];

export default function HomeView({ onAsk, onNavigate }: HomeViewProps) {
  const { user } = useAuth();
  const [prompt, setPrompt] = useState('');
  const canSend = prompt.trim().length > 0;
  const greetingName = user?.name.split(/\s+/)[0] ?? getGreetingName();

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = prompt.trim();
    if (!trimmed) return;
    setPrompt('');
    onAsk(trimmed);
  };

  return (
    <section className="relative max-w-[1200px] mx-auto w-full">
      {/* Soft concentric halo behind the hero, matching the reference */}
      <div
        aria-hidden
        className="pointer-events-none absolute inset-x-0 -top-16 h-[620px] overflow-hidden"
      >
        <div className="absolute left-1/2 top-0 h-[520px] w-[520px] -translate-x-1/2 rounded-full border border-brand-500/10" />
        <div className="absolute left-1/2 top-[58px] h-[420px] w-[680px] -translate-x-1/2 rounded-full border border-brand-500/10" />
        <div className="absolute left-1/2 top-[132px] h-[280px] w-[900px] -translate-x-1/2 rounded-full border border-brand-500/10" />
        <div className="absolute left-1/2 top-[110px] h-[300px] w-[1000px] -translate-x-1/2 rounded-full bg-[radial-gradient(ellipse,rgba(217,162,74,0.22),rgba(247,242,233,0)_68%)] blur-2xl" />
        <div className="absolute -left-32 top-24 h-64 w-64 rounded-full bg-[radial-gradient(circle,rgba(234,190,140,0.35),transparent_70%)] blur-3xl" />
        <div className="absolute -right-24 top-40 h-72 w-72 rounded-full bg-[radial-gradient(circle,rgba(217,162,74,0.18),transparent_70%)] blur-3xl" />
      </div>

      <div className="relative pt-8 pb-16 sm:pt-12 lg:pt-14">
        {/* Hero */}
        <motion.div
          initial={{ opacity: 0, y: 14 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.45, ease: 'easeOut' }}
          className="flex flex-col items-center text-center"
        >
          <div className="relative">
            <div
              aria-hidden
              className="absolute inset-0 scale-[1.55] rounded-full bg-brand-400/15 blur-2xl"
            />
            <PondoMark size="2xl" variant="cream" />
          </div>

          <h1 className="mt-9 text-[2.5rem] sm:text-5xl lg:text-[3.6rem] font-bold text-ivory tracking-[-0.04em] leading-[1.06]">
            Welcome back,{' '}
            <span className="bg-gradient-to-r from-brand-500 via-brand-600 to-brand-700 bg-clip-text text-transparent">
              {greetingName}!
            </span>
          </h1>
          <p className="mt-4 max-w-xl text-base sm:text-lg text-ivory-muted">
            Ask anything, get insights, or take action with PONDO AI.
          </p>
          <div className="mt-6 h-px w-44 bg-gradient-to-r from-transparent via-brand-500/70 to-transparent" />
        </motion.div>

        {/* Prompt composer — wired to the existing PONDO AI chat pipeline */}
        <motion.form
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.45, delay: 0.12, ease: 'easeOut' }}
          onSubmit={handleSubmit}
          className="mt-10 sm:mt-12 rounded-[26px] sm:rounded-[30px] border border-bronze bg-canvas-overlay/95 backdrop-blur px-4 py-4 sm:px-6 sm:py-5 shadow-[0_2px_4px_rgba(82,61,34,0.04),0_24px_60px_-30px_rgba(82,61,34,0.28)] focus-within:border-brand-400/70 transition-colors"
        >
          <div className="flex items-center gap-3 px-1">
            <Sparkles className="w-5 h-5 text-brand-500 shrink-0" />
            <input
              type="text"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="Ask anything to your AI agent..."
              aria-label="Ask PONDO AI"
              className="flex-1 min-w-0 bg-transparent text-[15px] sm:text-base text-ivory placeholder-ivory-faint focus:outline-none"
            />
          </div>

          <div className="mt-4 sm:mt-5 flex items-end sm:items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <ComposerActions onNavigate={onNavigate} variant="pill" />
              <button
                type="button"
                onClick={() => onNavigate('connectors')}
                className="inline-flex items-center gap-2 rounded-full border border-bronze bg-canvas-overlay px-4 py-2.5 text-sm font-medium text-ivory hover:bg-canvas-raised transition-colors"
              >
                <Plug className="w-4 h-4" />
                Connectors
              </button>
            </div>

            <button
              type="submit"
              disabled={!canSend}
              aria-label="Send prompt"
              className="shrink-0 w-12 h-12 rounded-full bg-gradient-to-br from-[#E8B45C] to-[#C98A2E] text-white flex items-center justify-center shadow-[0_10px_22px_-10px_rgba(151,99,22,0.75)] hover:brightness-[1.04] active:scale-[0.98] disabled:opacity-40 disabled:cursor-not-allowed transition-all"
            >
              <ArrowUp className="w-5 h-5" />
            </button>
          </div>
        </motion.form>

        {/* Existing suggestion shortcut, kept as a lightweight prompt chip */}
        <div className="mt-3 flex justify-center">
          <button
            type="button"
            onClick={() => onAsk(SUGGESTED_PROMPT)}
            className="group inline-flex max-w-full items-center gap-2 rounded-full px-3 py-1.5 text-xs text-ivory-muted hover:text-ivory transition-colors"
          >
            <Sparkles className="w-3.5 h-3.5 text-brand-500 shrink-0" />
            <span className="truncate">
              Try asking: &ldquo;{SUGGESTED_PROMPT}&rdquo;
            </span>
            <ArrowRight className="w-3.5 h-3.5 shrink-0 transition-transform group-hover:translate-x-0.5" />
          </button>
        </div>

        {/* Quick destinations */}
        <div className="mt-8 sm:mt-10 grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4 sm:gap-5">
          {FEATURE_CARDS.map(({ view, title, description, icon: Icon }, index) => (
            <motion.button
              key={view}
              type="button"
              initial={{ opacity: 0, y: 14 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.4, delay: 0.2 + index * 0.05, ease: 'easeOut' }}
              onClick={() => onNavigate(view)}
              className="group text-left rounded-[22px] border border-bronze bg-canvas-overlay p-5 shadow-card hover:-translate-y-0.5 hover:border-brand-200 transition-all duration-200"
            >
              <span className="w-11 h-11 rounded-xl bg-gradient-to-br from-brand-50 to-brand-100 border border-brand-200/70 flex items-center justify-center text-brand-600">
                <Icon className="w-5 h-5" />
              </span>

              <div className="mt-5 flex items-end justify-between gap-3">
                <span className="min-w-0">
                  <span className="block text-[15px] font-semibold text-ivory">
                    {title}
                  </span>
                  <span className="mt-1 block text-sm text-ivory-muted">
                    {description}
                  </span>
                </span>
                <span className="shrink-0 w-8 h-8 rounded-full border border-brand-200/70 bg-brand-50 flex items-center justify-center text-brand-600 group-hover:bg-brand-500 group-hover:border-brand-500 group-hover:text-white transition-colors">
                  <ArrowRight className="w-4 h-4" />
                </span>
              </div>
            </motion.button>
          ))}
        </div>
      </div>
    </section>
  );
}
