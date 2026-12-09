import { useEffect, useState } from 'react';
import { motion } from 'framer-motion';
import {
  ArrowUp,
  ArrowRight,
  Sparkles,
  BarChart3,
  Bot,
  Users,
  Plug,
  ShieldAlert,
  type LucideIcon,
} from 'lucide-react';
import PondoMark from '../../shared/components/PondoMark';
import ComposerActions from '../../shared/components/ComposerActions';
import type { View } from '../../shared/components/Sidebar';
import { getGreetingName } from '../../shared/constants';
import { useAuth } from '../auth/AuthProvider';
import { api } from '../../services/api';
import type { WorkspaceSuggestionsResponse, WorkspaceSuggestionItem } from '../../services/types';

interface HomeViewProps {
  /** Sends a prompt into the PONDO AI conversation (existing chat pipeline). */
  onAsk: (prompt: string) => void;
  /** Opens a saved chat thread directly. */
  onOpenChat?: (chatId: string) => void;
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

export default function HomeView({ onAsk, onOpenChat, onNavigate }: HomeViewProps) {
  const { user } = useAuth();
  const [prompt, setPrompt] = useState('');
  const [workspaceCtx, setWorkspaceCtx] = useState<WorkspaceSuggestionsResponse | null>(null);
  const canSend = prompt.trim().length > 0;
  const greetingName = user?.name.split(/\s+/)[0] ?? getGreetingName();

  useEffect(() => {
    const loadCtx = () => {
      api.getWorkspaceSuggestions().then(setWorkspaceCtx).catch(() => {});
    };
    loadCtx();
    window.addEventListener('pondo-kill-switch-changed', loadCtx);
    return () => window.removeEventListener('pondo-kill-switch-changed', loadCtx);
  }, []);

  const handleSuggestionClick = (item: WorkspaceSuggestionItem) => {
    if (item.chat_id && onOpenChat) {
      onOpenChat(item.chat_id);
      return;
    }
    if (item.prompt) {
      onAsk(item.prompt);
      return;
    }
    onNavigate((item.target_view as View) || 'chat');
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = prompt.trim();
    if (!trimmed) return;
    setPrompt('');
    onAsk(trimmed);
  };

  return (
    <section className="relative max-w-[1200px] mx-auto w-full h-full sm:h-auto flex flex-col sm:block">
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

      <div className="relative flex-1 min-h-0 flex flex-col justify-between sm:block pt-2 pb-1 sm:pt-12 sm:pb-16 lg:pt-14">
        {/* Center canvas on phone (ChatGPT / Claude style), top hero on desktop */}
        <div className="flex-1 min-h-0 overflow-y-auto sm:overflow-visible flex flex-col justify-center sm:block py-2 sm:py-0">
          {/* Hero */}
          <motion.div
            initial={{ opacity: 0, y: 14 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.45, ease: 'easeOut' }}
            className="flex flex-col items-center text-center"
          >
            <div className="relative scale-[0.68] sm:scale-100 origin-bottom -my-3 sm:my-0">
              <div
                aria-hidden
                className="absolute inset-0 scale-[1.55] rounded-full bg-brand-400/15 blur-2xl"
              />
              <PondoMark size="2xl" variant="cream" />
            </div>

            <h1 className="mt-2 sm:mt-9 text-[1.6rem] sm:text-5xl lg:text-[3.6rem] font-bold text-ivory tracking-[-0.04em] leading-[1.1] sm:leading-[1.06]">
              Welcome back,{' '}
              <span className="bg-gradient-to-r from-brand-500 via-brand-600 to-brand-700 bg-clip-text text-transparent">
                {greetingName}!
              </span>
            </h1>
            <p className="mt-1.5 sm:mt-4 max-w-xl text-sm sm:text-lg text-ivory-muted">
              Ask anything, get insights, or take action with PONDO AI.
            </p>
            <div className="mt-3 sm:mt-6 h-px w-32 sm:w-44 bg-gradient-to-r from-transparent via-brand-500/70 to-transparent" />
          </motion.div>

          {/* Mobile quick prompts + compact workspace chips (balanced medium density) */}
          <div className="mt-5 sm:hidden space-y-2.5 px-0.5">
            {(() => {
              const topItem = workspaceCtx?.suggestions?.[0];
              return (
                <button
                  type="button"
                  onClick={() =>
                    topItem ? handleSuggestionClick(topItem) : onAsk(SUGGESTED_PROMPT)
                  }
                  className="w-full flex items-center justify-between gap-2.5 rounded-2xl border border-bronze bg-canvas-overlay/90 px-3.5 py-3 text-left text-[13px] text-ivory hover:border-brand-400/70 transition-colors shadow-sm"
                >
                  <span className="flex items-center gap-2 min-w-0">
                    <Sparkles className="w-4 h-4 text-brand-500 shrink-0" />
                    <span className="truncate">
                      {topItem ? topItem.title : SUGGESTED_PROMPT}
                    </span>
                  </span>
                  <ArrowRight className="w-4 h-4 text-ivory-faint shrink-0" />
                </button>
              );
            })()}

            <div className="grid grid-cols-2 gap-2">
              {FEATURE_CARDS.map(({ view, title, description, icon: Icon }) => (
                <button
                  key={view}
                  type="button"
                  onClick={() => onNavigate(view)}
                  className="flex items-center gap-2.5 rounded-2xl border border-bronze bg-canvas-overlay/85 p-3 text-left hover:border-brand-300 transition-colors"
                >
                  <span className="w-8 h-8 rounded-xl bg-gradient-to-br from-brand-50 to-brand-100 border border-brand-200/70 flex items-center justify-center text-brand-600 shrink-0">
                    <Icon className="w-4 h-4" />
                  </span>
                  <span className="min-w-0">
                    <span className="block text-xs font-semibold text-ivory truncate">
                      {title}
                    </span>
                    <span className="block text-[11px] text-ivory-faint truncate">
                      {description}
                    </span>
                  </span>
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Prompt composer — pinned cleanly to thumb reach on phone, centered card on desktop */}
        <motion.form
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.45, delay: 0.12, ease: 'easeOut' }}
          onSubmit={handleSubmit}
          className="shrink-0 mt-2 sm:mt-12 rounded-[22px] sm:rounded-[30px] border border-bronze bg-canvas-overlay/95 backdrop-blur px-2.5 py-2 sm:px-6 sm:py-5 shadow-[0_2px_4px_rgba(82,61,34,0.04),0_24px_60px_-30px_rgba(82,61,34,0.28)] focus-within:border-brand-400/70 transition-colors"
        >
          {/* Phone single-bar layout (ChatGPT / Claude style) */}
          <div className="flex sm:hidden items-center gap-1.5">
            <ComposerActions onNavigate={onNavigate} variant="icon" />
            <input
              type="text"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="Message PONDO AI..."
              aria-label="Ask PONDO AI"
              className="flex-1 min-w-0 bg-transparent px-1 py-2 text-base text-ivory placeholder-ivory-faint focus:outline-none"
            />
            <button
              type="submit"
              disabled={!canSend}
              aria-label="Send prompt"
              className="shrink-0 w-11 h-11 rounded-full bg-gradient-to-br from-[#E8B45C] to-[#C98A2E] text-white flex items-center justify-center shadow-[0_8px_18px_-8px_rgba(151,99,22,0.75)] disabled:opacity-40 disabled:cursor-not-allowed transition-all"
            >
              <ArrowUp className="w-5 h-5" />
            </button>
          </div>

          {/* Desktop / sm+ composer layout (unchanged) */}
          <div className="hidden sm:block">
            <div className="flex items-center gap-3 px-1">
              <Sparkles className="w-5 h-5 text-brand-500 shrink-0" />
              <input
                type="text"
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder="Ask anything to your AI agent..."
                aria-label="Ask PONDO AI"
                className="flex-1 min-w-0 bg-transparent text-base text-ivory placeholder-ivory-faint focus:outline-none"
              />
            </div>

            <div className="mt-5 flex items-center justify-between gap-3">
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
          </div>
        </motion.form>

        {/* Previous-Task Contextual Suggestions & Quick Shortcut */}
        <div className="hidden sm:block mt-5 space-y-2.5">
          {workspaceCtx?.kill_switch_active && (
            <motion.div
              initial={{ opacity: 0, y: -4 }}
              animate={{ opacity: 1, y: 0 }}
              className="mx-auto max-w-2xl rounded-2xl border border-danger-500/40 bg-danger-100/40 px-4 py-2.5 flex items-center justify-between gap-3 text-xs"
            >
              <span className="inline-flex items-center gap-2 font-semibold text-danger-500">
                <ShieldAlert className="w-4 h-4 shrink-0" />
                AI Kill Switch is ON — all AI agents &amp; tasks are halted across this workspace.
              </span>
              <button
                type="button"
                onClick={() => onNavigate('automations')}
                className="shrink-0 font-bold text-danger-500 underline hover:opacity-80"
              >
                Manage
              </button>
            </motion.div>
          )}

          {workspaceCtx && workspaceCtx.suggestions.length > 0 ? (
            <div className="space-y-2">
              <p className="text-center text-xs text-ivory-muted">
                {workspaceCtx.greeting_context}
              </p>
              <div className="flex flex-wrap justify-center gap-2">
                {workspaceCtx.suggestions.slice(0, 4).map((item, idx) => (
                  <motion.button
                    key={item.id}
                    initial={{ opacity: 0, y: 6, scale: 0.98 }}
                    animate={{ opacity: 1, y: 0, scale: 1 }}
                    transition={{ duration: 0.18, delay: idx * 0.04, ease: [0.22, 1, 0.36, 1] }}
                    whileHover={{ y: -1 }}
                    type="button"
                    onClick={() => handleSuggestionClick(item)}
                    title={item.subtitle}
                    className="group inline-flex items-center gap-2 rounded-full border border-bronze bg-canvas-overlay/90 px-3.5 py-1.5 text-xs font-medium text-ivory hover:border-brand-400 hover:bg-canvas-raised transition-colors shadow-sm max-w-xs"
                  >
                    <Sparkles className="w-3.5 h-3.5 text-brand-500 shrink-0" />
                    <span className="truncate">{item.title}</span>
                    <ArrowRight className="w-3 h-3 text-ivory-faint shrink-0 transition-transform group-hover:translate-x-0.5" />
                  </motion.button>
                ))}
              </div>
            </div>
          ) : (
            <div className="flex justify-center">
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
          )}
        </div>

        {/* Desktop quick destinations */}
        <div className="hidden sm:grid mt-10 grid-cols-2 xl:grid-cols-4 gap-5">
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
