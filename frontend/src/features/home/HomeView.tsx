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
  iconStyle: string;
}

const FEATURE_CARDS: FeatureCard[] = [
  {
    view: 'analytics',
    title: 'View Analytics',
    description: 'Track your growth.',
    icon: BarChart3,
    iconStyle: 'bg-brand-100 text-brand-800',
  },
  {
    view: 'agents',
    title: 'Build AI Agents',
    description: 'Automate your work.',
    icon: Bot,
    iconStyle: 'bg-peach-100 text-peach-800',
  },
  {
    view: 'leads',
    title: 'Manage Leads',
    description: 'Nurture every buyer.',
    icon: Users,
    iconStyle: 'bg-success-100 text-success-700',
  },
  {
    view: 'connectors',
    title: 'Connect Tools',
    description: 'WhatsApp, email & more.',
    icon: Plug,
    iconStyle: 'bg-canvas-raised text-ink-muted',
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
    <section className="mx-auto flex h-full w-full max-w-6xl flex-col sm:block sm:h-auto sm:pb-10">
      <div className="home-assistant relative flex min-h-0 flex-1 flex-col sm:block sm:rounded-3xl sm:border sm:border-bronze sm:p-7 xl:p-10">
        <div className="flex min-h-0 flex-1 flex-col overflow-y-auto py-2 sm:block sm:overflow-visible sm:py-0">
          {/* Hero */}
          <motion.div
            initial={{ opacity: 0, y: 14 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.45, ease: 'easeOut' }}
            className="mt-auto flex shrink-0 flex-col items-center text-center sm:mt-0 sm:flex-row-reverse sm:justify-between sm:gap-6 sm:text-left"
          >
            <div aria-hidden className="sm:mr-5 xl:mr-8">
              <PondoMark size="xl" variant="cream" />
            </div>
            <div className="min-w-0">
              <h1 className="mt-5 break-words text-[1.85rem] font-semibold leading-tight tracking-[-0.045em] text-ivory sm:mt-0 sm:text-4xl xl:text-5xl">
                Welcome back, <span className="text-brand-700">{greetingName}!</span>
              </h1>
              <p className="mt-2 max-w-xl text-sm leading-relaxed text-ivory-muted sm:text-base">
                Ask anything, get insights, or take action with PONDO AI.
              </p>
            </div>
          </motion.div>

          {/* Mobile quick prompts + compact workspace chips (balanced medium density) */}
          <div className="mb-auto mt-6 shrink-0 space-y-2.5 px-0.5 sm:hidden">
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
              {FEATURE_CARDS.map(({ view, title, description, icon: Icon, iconStyle }) => (
                <button
                  key={view}
                  type="button"
                  onClick={() => onNavigate(view)}
                  className="flex items-center gap-2.5 rounded-2xl border border-bronze bg-canvas-overlay/85 p-3 text-left hover:border-brand-300 transition-colors"
                >
                  <span className={`grid h-8 w-8 shrink-0 place-items-center rounded-lg ${iconStyle}`}>
                    <Icon className="w-4 h-4" />
                  </span>
                  <span className="min-w-0">
                    <span className="block text-xs font-semibold text-ivory truncate">
                      {title}
                    </span>
                    <span className="mt-0.5 block text-[11px] leading-snug text-ivory-muted">
                      {description}
                    </span>
                  </span>
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Prompt composer — pinned cleanly to thumb reach on phone, centered card on desktop */}
        <motion.div
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.45, delay: 0.12, ease: 'easeOut' }}
          role="region"
          aria-label="Prompt PONDO AI"
          className="relative z-10 mt-3 shrink-0 rounded-2xl border border-bronze-light bg-canvas-soft px-2.5 py-2 shadow-card transition-shadow focus-within:border-brand-600 focus-within:ring-2 focus-within:ring-brand-200 sm:mt-8 sm:rounded-[20px] sm:px-5 sm:py-5"
        >
          {/* Phone single-bar layout (ChatGPT / Claude style) */}
          <div className="flex sm:hidden items-center gap-1.5">
            <ComposerActions onNavigate={onNavigate} variant="icon" />
            <textarea
              id="pondo-home-prompt-mobile"
              name="pondo_prompt_mobile"
              rows={1}
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  if (canSend) {
                    const trimmed = prompt.trim();
                    setPrompt('');
                    onAsk(trimmed);
                  }
                }
              }}
              inputMode="text"
              enterKeyHint="send"
              autoComplete="off"
              autoCorrect="on"
              autoCapitalize="sentences"
              spellCheck={true}
              data-lpignore="true"
              data-1p-ignore="true"
              data-bwignore="true"
              data-form-type="other"
              placeholder="Message PONDO AI..."
              aria-label="Ask PONDO AI"
              className="flex-1 min-w-0 max-h-28 resize-none overflow-y-auto bg-transparent px-1 py-2 text-base leading-snug text-ivory placeholder-ivory-faint focus:outline-none"
            />
            <button
              type="button"
              onClick={() => handleSubmit({ preventDefault: () => {} } as React.FormEvent)}
              disabled={!canSend}
              aria-label="Send prompt"
              className="shrink-0 w-11 h-11 rounded-full bg-gradient-to-br from-[#E8B45C] to-[#C98A2E] text-white flex items-center justify-center shadow-[0_8px_18px_-8px_rgba(151,99,22,0.75)] disabled:opacity-40 disabled:cursor-not-allowed transition-all"
            >
              <ArrowUp className="w-5 h-5" />
            </button>
          </div>

          {/* Desktop composer */}
          <div className="hidden sm:block">
            <div className="flex items-center gap-3 px-1">
              <Sparkles className="w-5 h-5 text-brand-500 shrink-0" />
              <textarea
                id="pondo-home-prompt-desktop"
                name="pondo_prompt"
                rows={1}
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    if (canSend) {
                      const trimmed = prompt.trim();
                      setPrompt('');
                      onAsk(trimmed);
                    }
                  }
                }}
                inputMode="text"
                enterKeyHint="send"
                autoComplete="off"
                autoCorrect="on"
                autoCapitalize="sentences"
                spellCheck={true}
                data-lpignore="true"
                data-1p-ignore="true"
                data-bwignore="true"
                data-form-type="other"
                placeholder="Ask PONDO AI a question…"
                aria-label="Ask PONDO AI"
                className="flex-1 min-w-0 max-h-32 resize-none overflow-y-auto bg-transparent text-base leading-snug text-ivory placeholder-ivory-faint focus:outline-none"
              />
            </div>

            <div className="mt-5 flex items-center justify-between gap-3 border-t border-bronze-faint pt-3">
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
                type="button"
                onClick={() => handleSubmit({ preventDefault: () => {} } as React.FormEvent)}
                disabled={!canSend}
                aria-label="Send prompt"
                className="shrink-0 w-12 h-12 rounded-full bg-gradient-to-br from-[#E8B45C] to-[#C98A2E] text-white flex items-center justify-center shadow-[0_10px_22px_-10px_rgba(151,99,22,0.75)] hover:brightness-[1.04] active:scale-[0.98] disabled:opacity-40 disabled:cursor-not-allowed transition-all"
              >
                <ArrowUp className="w-5 h-5" />
              </button>
            </div>
          </div>
        </motion.div>

        {/* Previous-Task Contextual Suggestions & Quick Shortcut */}
        <div className="mt-5 hidden space-y-2.5 sm:block">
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
              <p className="text-xs leading-relaxed text-ivory-muted">
                {workspaceCtx.greeting_context}
              </p>
              <div className="flex flex-wrap gap-2">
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

      </div>

      <div className="mt-8 hidden sm:block">
        <h2 className="text-lg font-semibold tracking-tight text-ivory">Workspace shortcuts</h2>
        <div className="mt-3 grid grid-cols-2 gap-3 xl:grid-cols-4">
          {FEATURE_CARDS.map(({ view, title, description, icon: Icon, iconStyle }, index) => (
            <motion.button
              key={view}
              type="button"
              initial={{ opacity: 0, y: 14 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.4, delay: 0.2 + index * 0.05, ease: 'easeOut' }}
              onClick={() => onNavigate(view)}
              className="group relative flex h-full flex-col rounded-2xl border border-bronze bg-canvas-soft p-5 text-left shadow-card transition-colors hover:border-brand-400"
            >
              <span className={`grid h-11 w-11 place-items-center rounded-xl ${iconStyle}`}>
                <Icon className="w-5 h-5" />
              </span>

              <div className="mt-4">
                <span className="min-w-0">
                  <span className="block text-[15px] font-semibold text-ivory">
                    {title}
                  </span>
                  <span className="mt-1 block text-sm text-ivory-muted">
                    {description}
                  </span>
                </span>
                <span className="absolute right-4 top-5 text-ivory-faint transition-colors group-hover:text-brand-700">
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
