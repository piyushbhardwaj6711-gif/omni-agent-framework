import { useEffect, useRef, useState } from 'react';
import {
  ArrowUp,
  ArrowRight,
  Sparkles,
  BarChart3,
  Bot,
  Users,
  Plug,
  ShieldAlert,
  Loader2,
  MessageCircle,
  ClipboardCheck,
  type LucideIcon,
} from 'lucide-react';
import PondoMark from '../../shared/components/PondoMark';
import ComposerActions from '../../shared/components/ComposerActions';
import type { View } from '../../shared/components/Sidebar';
import { getGreetingName } from '../../shared/constants';
import { useAuth } from '../auth/AuthProvider';
import { api } from '../../services/api';
import { getWhatsAppStatus } from '../../services/connectors';
import type { WhatsAppStatus } from '../../services/connectorTypes';
import type { WorkspaceSuggestionsResponse, WorkspaceSuggestionItem } from '../../services/types';

interface HomeViewProps {
  /** Sends a prompt into the PONDO AI conversation (existing chat pipeline). */
  onAsk: (prompt: string) => void;
  /** Opens a saved chat thread directly. */
  onOpenChat?: (chatId: string) => void;
  /** Navigates to builder surfaces from the composer action menu. */
  onNavigate: (view: View) => void;
  /** Opens a specific WhatsApp Inbox tab directly (e.g. review queue). */
  onOpenWhatsAppTab?: (tab: 'inbox' | 'deals' | 'reports' | 'bulk' | 'reviews') => void;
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
    title: 'Analytics',
    description: 'Pipeline & KPIs',
    icon: BarChart3,
    iconStyle: 'bg-brand-100 text-brand-800',
  },
  {
    view: 'agents',
    title: 'AI Agents',
    description: 'Rules & safety',
    icon: Bot,
    iconStyle: 'bg-peach-100 text-peach-800',
  },
  {
    view: 'leads',
    title: 'Buyer Leads',
    description: 'Scored pipeline',
    icon: Users,
    iconStyle: 'bg-success-100 text-success-700',
  },
  {
    view: 'connectors',
    title: 'Connectors',
    description: 'WhatsApp & tools',
    icon: Plug,
    iconStyle: 'bg-canvas-raised text-ink-muted',
  },
];

export default function HomeView({ onAsk, onOpenChat, onNavigate, onOpenWhatsAppTab }: HomeViewProps) {
  const { user } = useAuth();
  const [prompt, setPrompt] = useState('');
  const [workspaceCtx, setWorkspaceCtx] = useState<WorkspaceSuggestionsResponse | null>(null);
  const [waStatus, setWaStatus] = useState<WhatsAppStatus | null>(null);
  const [pendingReviews, setPendingReviews] = useState(0);
  const desktopTextareaRef = useRef<HTMLTextAreaElement | null>(null);
  const canSend = prompt.trim().length > 0;
  const greetingName = user?.name.split(/\s+/)[0] ?? getGreetingName();

  useEffect(() => {
    let active = true;
    const refreshWaStatus = (silent = false) => {
      getWhatsAppStatus()
        .then((status) => {
          if (active) setWaStatus(status);
        })
        .catch(() => {
          if (active && !silent) setWaStatus(null);
        });
    };
    const loadCtx = () => {
      api.getWorkspaceSuggestions().then(setWorkspaceCtx).catch(() => {});
      refreshWaStatus(false);
      api
        .whatsappReview<Array<{ state: string }>>('')
        .then((items) =>
          setPendingReviews(Array.isArray(items) ? items.filter((p) => p.state === 'pending').length : 0),
        )
        .catch(() => setPendingReviews(0));
    };
    loadCtx();
    const pollWa = () => {
      if (!document.hidden) refreshWaStatus(true);
    };
    const timer = window.setInterval(pollWa, 15000);
    const handleVisibilityChange = () => {
      if (!document.hidden) refreshWaStatus(true);
    };
    document.addEventListener('visibilitychange', handleVisibilityChange);
    window.addEventListener('pondo-kill-switch-changed', loadCtx);
    return () => {
      active = false;
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
      window.removeEventListener('pondo-kill-switch-changed', loadCtx);
    };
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
    <section className="mx-auto w-full max-w-6xl pb-6 sm:pb-8 [@media(min-width:640px)_and_(max-height:680px)]:sm:pb-2">
      <div className="home-assistant relative flex flex-col gap-3 rounded-2xl border border-bronze bg-canvas-overlay p-4 shadow-sm sm:block sm:rounded-3xl sm:p-6 xl:p-9 [@media(min-width:640px)_and_(max-height:680px)]:sm:p-4">
        <div className="flex flex-col">
          {/* Operator Command Header — keeps greeting crisp on 1 line and status pills balanced */}
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
              <div className="flex min-w-0 items-center gap-2.5">
                <PondoMark size="sm" />
                <h1 className="truncate text-xl min-[360px]:text-2xl font-bold leading-tight tracking-tight text-ivory sm:text-[1.75rem] lg:text-[1.9rem] [@media(min-width:640px)_and_(max-height:680px)]:text-[1.55rem]">
                  Welcome back, <span className="text-brand-800">{greetingName}</span>
                </h1>
              </div>

              {/* Live Operator Next-Action Status Strip */}
              <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2">
                {pendingReviews > 0 && (
                  <button
                    type="button"
                    onClick={() => onOpenWhatsAppTab ? onOpenWhatsAppTab('reviews') : onNavigate('whatsapp-inbox')}
                    className="inline-flex max-w-full items-center gap-1.5 rounded-xl border border-warning-600/45 bg-warning-100 px-3 py-1.5 text-xs font-semibold text-warning-700 hover:bg-warning-200/70 transition-colors"
                  >
                    <ClipboardCheck className="w-4 h-4 shrink-0" />
                    <span className="truncate">{pendingReviews} awaiting approval</span>
                    <ArrowRight className="w-3.5 h-3.5 shrink-0" />
                  </button>
                )}
                {waStatus && (() => {
                  const isReconnecting = !waStatus.connected && waStatus.status === 'reconnecting';
                  return (
                    <button
                      type="button"
                      onClick={() =>
                        waStatus.connected
                          ? (onOpenWhatsAppTab ? onOpenWhatsAppTab('inbox') : onNavigate('whatsapp-inbox'))
                          : onNavigate('connectors')
                      }
                      className={`inline-flex max-w-full items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-semibold transition-colors ${
                        waStatus.connected
                          ? 'border-success-600/40 bg-success-100 text-success-700 hover:bg-success-200/60'
                          : isReconnecting
                            ? 'border-warning-600/45 bg-warning-100 text-warning-700 hover:bg-warning-200/70'
                            : 'border-bronze bg-canvas-raised text-ivory hover:border-brand-600'
                      }`}
                    >
                      {isReconnecting ? (
                        <Loader2 className="w-3.5 h-3.5 shrink-0 animate-spin" aria-hidden="true" />
                      ) : (
                        <MessageCircle className="w-3.5 h-3.5 shrink-0" />
                      )}
                      <span className="truncate">
                        {waStatus.connected
                          ? `WhatsApp connected${waStatus.display_phone_number ? ` · ${waStatus.display_phone_number}` : ''}`
                          : isReconnecting
                            ? 'Reconnecting WhatsApp…'
                            : 'WhatsApp not connected'}
                      </span>
                    </button>
                  );
                })()}
              </div>
            </div>
            <p className="text-sm leading-relaxed text-ivory-muted [@media(min-width:640px)_and_(max-height:680px)]:text-xs">
              Handle customer approvals, inspect WhatsApp threads, or ask PONDO AI to prepare next actions.
            </p>
          </div>

          {/* Mobile + Desktop Kill Switch active alert — visible on all screen sizes */}
          {workspaceCtx?.kill_switch_active && (
            <div
              role="alert"
              className="mt-3 rounded-2xl border border-danger-500/45 bg-danger-100 px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs"
            >
              <span className="inline-flex items-center gap-2 font-semibold text-danger-700">
                <ShieldAlert className="w-4 h-4 shrink-0" />
                AI Kill Switch is ON — all AI agents &amp; tasks are halted across this workspace.
              </span>
              <button
                type="button"
                onClick={() => onNavigate('automations')}
                className="shrink-0 font-bold text-danger-700 underline hover:opacity-80"
              >
                Manage
              </button>
            </div>
          )}

          {/* Mobile quick prompts + compact workspace chips (kept inline to avoid dead empty space) */}
          <div className="mt-3 space-y-2.5 sm:hidden">
            {(() => {
              const topItem = workspaceCtx?.suggestions?.[0];
              return (
                <button
                  type="button"
                  onClick={() =>
                    topItem ? handleSuggestionClick(topItem) : onAsk(SUGGESTED_PROMPT)
                  }
                  className="w-full flex items-center justify-between gap-2.5 rounded-2xl border border-bronze bg-canvas-soft px-3.5 py-3 text-left text-xs font-medium text-ivory hover:border-brand-600 transition-colors"
                >
                  <span className="flex items-center gap-2 min-w-0">
                    <Sparkles className="w-4 h-4 text-brand-700 shrink-0" />
                    <span className="truncate">
                      {topItem ? topItem.title : SUGGESTED_PROMPT}
                    </span>
                  </span>
                  <ArrowRight className="w-4 h-4 text-ivory-muted shrink-0" />
                </button>
              );
            })()}

            <div className="grid grid-cols-2 auto-rows-fr gap-2">
              {FEATURE_CARDS.map(({ view, title, description, icon: Icon, iconStyle }) => (
                <button
                  key={view}
                  type="button"
                  onClick={() => onNavigate(view)}
                  className="flex h-full items-start gap-2 rounded-2xl border border-bronze bg-canvas-soft p-3 text-left hover:border-brand-600 transition-colors"
                >
                  <span className={`grid h-8 w-8 shrink-0 place-items-center rounded-lg ${iconStyle}`}>
                    <Icon className="w-4 h-4" />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-xs font-semibold leading-snug text-ivory">
                      {title}
                    </span>
                    <span className="mt-0.5 block text-xs leading-snug text-ivory-muted line-clamp-2">
                      {description}
                    </span>
                  </span>
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Prompt composer — cohesive card inside flow on mobile and desktop */}
        <div
          role="region"
          aria-label="Prompt PONDO AI"
          className="composer-shell relative z-10 mt-1 rounded-2xl border border-bronze-light bg-canvas-soft px-3 py-2.5 shadow-card transition-shadow sm:mt-5 sm:rounded-[20px] sm:px-5 sm:py-3.5 [@media(min-width:640px)_and_(max-height:680px)]:sm:mt-3 [@media(min-width:640px)_and_(max-height:680px)]:sm:px-4 [@media(min-width:640px)_and_(max-height:680px)]:sm:py-2.5"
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
              placeholder="Message PONDO AI"
              aria-label="Ask PONDO AI"
              className="flex-1 min-w-0 max-h-28 resize-none overflow-y-auto bg-transparent px-1 py-2 text-base leading-snug text-ivory placeholder-ivory-faint focus:outline-none"
            />
            <button
              type="button"
              onClick={() => handleSubmit({ preventDefault: () => {} } as React.FormEvent)}
              disabled={!canSend}
              aria-label="Send prompt"
              className="shrink-0 w-11 h-11 rounded-full bg-gradient-to-br from-[#E8B45C] to-[#C98A2E] text-ink flex items-center justify-center shadow-[0_8px_18px_-8px_rgba(151,99,22,0.75)] disabled:opacity-40 disabled:cursor-not-allowed transition-all"
            >
              <ArrowUp className="w-5 h-5" />
            </button>
          </div>

          {/* Desktop composer */}
          <div className="hidden sm:block">
            <div className="flex items-center gap-3 px-1">
              <Sparkles className="w-5 h-5 text-brand-500 shrink-0" />
              <textarea
                ref={desktopTextareaRef}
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

            <div className="mt-4 flex items-center justify-between gap-3 border-t border-bronze-faint pt-2.5 [@media(min-width:640px)_and_(max-height:680px)]:mt-2 [@media(min-width:640px)_and_(max-height:680px)]:pt-2">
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
                className="shrink-0 w-12 h-12 rounded-full bg-gradient-to-br from-[#E8B45C] to-[#C98A2E] text-ink flex items-center justify-center shadow-[0_10px_22px_-10px_rgba(151,99,22,0.75)] hover:brightness-[1.04] active:scale-[0.98] disabled:opacity-40 disabled:cursor-not-allowed transition-all"
              >
                <ArrowUp className="w-5 h-5" />
              </button>
            </div>
          </div>
        </div>

        {/* Previous-Task Contextual Suggestions & Quick Shortcut */}
        <div className="mt-4 hidden space-y-2 sm:block sm:min-h-[3.25rem] [@media(min-width:640px)_and_(max-height:680px)]:mt-2 [@media(min-width:640px)_and_(max-height:680px)]:space-y-1 [@media(min-width:640px)_and_(max-height:680px)]:min-h-0">
          {workspaceCtx && workspaceCtx.suggestions.length > 0 ? (
            <div className="space-y-1.5">
              <p className="text-xs leading-relaxed text-ivory-muted">
                {workspaceCtx.greeting_context}
              </p>
              <div className="flex flex-wrap gap-2 [@media(min-width:640px)_and_(max-height:680px)]:flex-nowrap [@media(min-width:640px)_and_(max-height:680px)]:overflow-x-auto scrollbar-hide">
                {workspaceCtx.suggestions.slice(0, 4).map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => handleSuggestionClick(item)}
                    title={item.subtitle}
                    className="group inline-flex max-w-full sm:max-w-xl shrink-0 items-center gap-2 rounded-full border border-bronze bg-canvas-overlay/90 px-3.5 py-1.5 text-xs font-medium text-ivory hover:border-brand-400 hover:bg-canvas-raised transition-colors shadow-sm"
                  >
                    <Sparkles className="w-3.5 h-3.5 text-brand-700 shrink-0" />
                    <span className="truncate">{item.title}</span>
                    <ArrowRight className="w-3 h-3 text-ivory-muted shrink-0 transition-transform group-hover:translate-x-0.5" />
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="flex justify-center">
              <button
                type="button"
                onClick={() => {
                  setPrompt(SUGGESTED_PROMPT);
                  desktopTextareaRef.current?.focus();
                }}
                className="group inline-flex max-w-full items-center gap-2 rounded-full px-3 py-1.5 text-xs text-ivory-muted hover:text-ivory transition-colors"
              >
                <Sparkles className="w-3.5 h-3.5 text-brand-700 shrink-0" />
                <span className="truncate">
                  Try asking: &ldquo;{SUGGESTED_PROMPT}&rdquo;
                </span>
                <ArrowRight className="w-3.5 h-3.5 shrink-0 transition-transform group-hover:translate-x-0.5" />
              </button>
            </div>
          )}
        </div>

      </div>

      <div className="mt-6 hidden sm:block [@media(min-width:640px)_and_(max-height:680px)]:mt-2">
        <h2 className="text-base sm:text-lg font-semibold tracking-tight text-ivory [@media(min-width:640px)_and_(max-height:680px)]:text-sm">Workspace shortcuts</h2>
        <div className="mt-2.5 grid grid-cols-2 gap-3 xl:grid-cols-4 [@media(min-width:640px)_and_(max-height:680px)]:mt-1.5 [@media(min-width:640px)_and_(max-height:680px)]:grid-cols-4 [@media(min-width:640px)_and_(max-height:680px)]:gap-2.5">
          {FEATURE_CARDS.map(({ view, title, description, icon: Icon, iconStyle }) => (
            <button
              key={view}
              type="button"
              onClick={() => onNavigate(view)}
              className="group relative flex h-full flex-col rounded-2xl border border-bronze bg-canvas-soft p-4 text-left shadow-card transition-colors hover:border-brand-400 sm:p-5 [@media(min-width:640px)_and_(max-height:680px)]:flex-row [@media(min-width:640px)_and_(max-height:680px)]:items-center [@media(min-width:640px)_and_(max-height:680px)]:gap-2.5 [@media(min-width:640px)_and_(max-height:680px)]:p-2.5"
            >
              <span className={`grid h-10 w-10 shrink-0 place-items-center rounded-xl [@media(min-width:640px)_and_(max-height:680px)]:h-9 [@media(min-width:640px)_and_(max-height:680px)]:w-9 ${iconStyle}`}>
                <Icon className="w-5 h-5" />
              </span>

              <span className="mt-3 block min-w-0 flex-1 [@media(min-width:640px)_and_(max-height:680px)]:mt-0 [@media(min-width:640px)_and_(max-height:680px)]:pr-5">
                <span className="block min-w-0">
                  <span className="block text-[15px] font-semibold text-ivory [@media(min-width:640px)_and_(max-height:680px)]:text-sm [@media(min-width:640px)_and_(max-height:680px)]:leading-tight">
                    {title}
                  </span>
                  <span className="mt-1 block text-sm text-ivory-muted [@media(min-width:640px)_and_(max-height:680px)]:mt-0.5 [@media(min-width:640px)_and_(max-height:680px)]:text-xs [@media(min-width:640px)_and_(max-height:680px)]:leading-snug">
                    {description}
                  </span>
                </span>
                <span className="absolute right-4 top-5 [@media(min-width:640px)_and_(max-height:680px)]:right-3 [@media(min-width:640px)_and_(max-height:680px)]:top-1/2 [@media(min-width:640px)_and_(max-height:680px)]:-translate-y-1/2 text-ivory-muted transition-colors group-hover:text-brand-700">
                  <ArrowRight className="w-4 h-4" />
                </span>
              </span>
            </button>
          ))}
        </div>
      </div>
    </section>
  );
}
