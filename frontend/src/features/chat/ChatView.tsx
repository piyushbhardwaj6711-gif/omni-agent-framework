import { useState, useEffect, useRef, useCallback } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import {
  Bot,
  Loader2,
  MessageCircle,
  UserPlus,
  CalendarCheck,
  History,
  MessageSquarePlus,
  Trash2,
  X,
  MessageSquare,
  Sparkles,
} from 'lucide-react';
import ChatMessage from './ChatMessage';
import ChatInput from './ChatInput';
import PropertyCard from './PropertyCard';
import TypingIndicator from './TypingIndicator';
import ModalSurface from '../../shared/components/ModalSurface';
import ViewSkeleton from '../../shared/components/ViewSkeleton';
import { api } from '../../services/api';
import { getWhatsAppStatus } from '../../services/connectors';
import type { WhatsAppStatus } from '../../services/connectorTypes';
import type {
  Message,
  Property,
  AgentResponse,
  ChatSessionSummary,
} from '../../services/types';
import type { View } from '../../shared/components/Sidebar';

function Evidence({ value }: { value: unknown }) {
  if (!value || typeof value !== 'object') return null;
  const { source, locator } = value as Record<string, unknown>;
  if (typeof source !== 'string') return null;
  return (
    <div className="mt-2 text-xs text-ivory-muted break-words">
      Approved source · {source}{typeof locator === 'string' && locator && ' · ' + locator}
    </div>
  );
}

const QUICK_REPLIES = [
  'Negotiate with +919822001122 at 11 a.m. asking 1.2 Cr target 1.12 Cr floor 1.05 Cr',
  'Check my WhatsApp customer reports & deals',
  'Show my scheduled tasks',
  'Remind me daily at 10 AM to follow up with Baner 3BHK leads',
];

const WELCOME_FALLBACK =
  'Namaste! Main **PONDO AI** hoon.\n\nAap mujhse kisi bhi customer se baat karne, deal negotiate karne, **11 AM ya kisi bhi time ke liye task/reminder schedule karne**, ya CRM customer reports dekhne ke liye bol sakte hain.';

interface ChatEntry {
  message: Message;
  properties?: Property[];
  metadata?: Record<string, unknown>;
}

interface ChatViewProps {
  /** Optional prompt handed off from Home composer or Report suggestion. */
  initialPrompt?: string;
  /** Called immediately after reading initialPrompt so switching tabs never replays it. */
  onConsumePrompt?: () => void;
  /** Preserved active chat ID across navigation tabs. */
  activeChatId?: string | null;
  onSelectChatId?: (id: string | null) => void;
  /** Enables composer actions that navigate elsewhere in the shell. */
  onNavigate?: (view: View) => void;
}

export default function ChatView({
  initialPrompt,
  onConsumePrompt,
  activeChatId = null,
  onSelectChatId,
  onNavigate,
}: ChatViewProps) {
  const [entries, setEntries] = useState<ChatEntry[]>([]);
  const [restoring, setRestoring] = useState(true);
  const [isTyping, setIsTyping] = useState(false);
  const [conversationId, setConversationId] = useState<string | null>(activeChatId);
  const [sessions, setSessions] = useState<ChatSessionSummary[]>([]);
  const [historyOpen, setHistoryOpen] = useState(true);
  const [mobileHistoryOpen, setMobileHistoryOpen] = useState(false);
  const [notification, setNotification] = useState<string | null>(null);
  const [quickReplies, setQuickReplies] = useState<string[]>(QUICK_REPLIES);
  const [waStatus, setWaStatus] = useState<WhatsAppStatus | null>(null);
  const [waStatusLoaded, setWaStatusLoaded] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const initRef = useRef(false);
  const initialPromptRef = useRef<string | null>(initialPrompt ?? null);

  const scrollToBottom = useCallback(() => {
    setTimeout(() => {
      scrollRef.current?.scrollTo({
        top: scrollRef.current.scrollHeight,
        behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth',
      });
    }, 100);
  }, []);

  const refreshSessions = useCallback(async () => {
    try {
      const res = await api.listConversations();
      const list = res.conversations ?? [];
      setSessions(list);
      return list;
    } catch {
      return [] as ChatSessionSummary[];
    }
  }, []);

  const showNotification = (msg: string) => {
    setNotification(msg);
    setTimeout(() => setNotification(null), 3000);
  };

  const makeWelcomeEntry = (welcomeText = WELCOME_FALLBACK): ChatEntry => ({
    message: {
      id: 'welcome',
      role: 'agent',
      content: welcomeText,
      timestamp: new Date().toISOString(),
    },
  });

  const handleSendRef = useRef<(text: string) => Promise<void>>(async () => {});

  const startDraftCanvas = useCallback(() => {
    setConversationId(null);
    onSelectChatId?.(null);
    setEntries([makeWelcomeEntry()]);
    setMobileHistoryOpen(false);
  }, [onSelectChatId]);

  const loadPreviousChat = useCallback(
    async (id: string) => {
      try {
        const conv = await api.getConversation(id);
        setConversationId(conv.id);
        onSelectChatId?.(conv.id);
        const restored: ChatEntry[] = (conv.messages ?? []).map((m) => {
          const normalizedRole = (String(m.role || 'agent').toLowerCase() === 'user'
            ? 'user'
            : 'agent') as Message['role'];
          const meta = (m.metadata || {}) as Record<string, unknown>;
          return {
            message: {
              id: m.id,
              role: normalizedRole,
              content: m.content,
              timestamp: m.timestamp,
              metadata: meta,
            },
            properties: Array.isArray(meta.properties)
              ? (meta.properties as Property[])
              : undefined,
            metadata: (meta.metadata as Record<string, unknown> | undefined) || meta,
          };
        });
        setEntries(restored.length > 0 ? restored : [makeWelcomeEntry()]);
        setMobileHistoryOpen(false);
      } catch {
        showNotification('Could not load previous chat');
      }
    },
    [onSelectChatId],
  );

  const handleDeleteChat = async (e: React.MouseEvent, id: string) => {
    e.stopPropagation();
    try {
      await api.deleteConversation(id);
      const list = await refreshSessions();
      if (conversationId === id) {
        if (list.length > 0) {
          await loadPreviousChat(list[0].id);
        } else {
          startDraftCanvas();
        }
      }
    } catch (err) {
      showNotification(err instanceof Error ? err.message : 'Could not delete conversation.');
    }
  };

  // Initialize cleanly: either consume Home prompt ONCE or restore existing chat history (no duplicate sessions)
  useEffect(() => {
    if (initRef.current) return;
    initRef.current = true;

    (async () => {
      const promptToRun = initialPromptRef.current;
      initialPromptRef.current = null;
      if (promptToRun) {
        onConsumePrompt?.();
        try {
          const res = await api.startConversation();
          setConversationId(res.conversation_id);
          onSelectChatId?.(res.conversation_id);
          setEntries([makeWelcomeEntry(res.welcome_message || WELCOME_FALLBACK)]);
          await refreshSessions();
          await handleSendRef.current(promptToRun);
        } catch {
          setEntries([makeWelcomeEntry()]);
          await handleSendRef.current(promptToRun);
        }
        return;
      }

      const list = await refreshSessions();
      api
        .getWorkspaceSuggestions()
        .then((ctx) => {
          const dyn = ctx.suggestions.map((s) => s.prompt).filter(Boolean);
          if (dyn.length > 0) setQuickReplies(dyn.slice(0, 4));
        })
        .catch(() => {});
      const targetId =
        activeChatId && list.some((s) => s.id === activeChatId)
          ? activeChatId
          : list[0]?.id ?? null;

      if (targetId) {
        await loadPreviousChat(targetId);
      } else {
        startDraftCanvas();
      }
    })().finally(() => setRestoring(false));
  }, [activeChatId, loadPreviousChat, onConsumePrompt, onSelectChatId, refreshSessions, startDraftCanvas]);

  useEffect(() => {
    scrollToBottom();
  }, [entries, isTyping, scrollToBottom]);

  useEffect(() => {
    let active = true;
    const refreshWaStatus = () => {
      if (document.hidden) return;
      getWhatsAppStatus()
        .then((status) => {
          if (!active) return;
          setWaStatus(status);
          setWaStatusLoaded(true);
        })
        .catch(() => {
          if (!active) return;
          setWaStatus(null);
          setWaStatusLoaded(true);
        });
    };
    refreshWaStatus();
    const timer = window.setInterval(refreshWaStatus, 15000);
    const handleVisibilityChange = () => {
      if (!document.hidden) refreshWaStatus();
    };
    document.addEventListener('visibilitychange', handleVisibilityChange);
    return () => {
      active = false;
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    };
  }, []);

  const handleSend = async (text: string) => {
    const userMsg: Message = {
      id: `user-${Date.now()}`,
      role: 'user',
      content: text,
      timestamp: new Date().toISOString(),
    };
    setEntries((prev) => [...prev, { message: userMsg }]);
    setIsTyping(true);

    try {
      let cid = conversationId;
      if (!cid) {
        const started = await api.startConversation();
        cid = started.conversation_id;
        setConversationId(cid);
        onSelectChatId?.(cid);
      }

      const response: AgentResponse = await api.sendMessage(cid, text);

      const agentMsg: Message = {
        id: `agent-${Date.now()}`,
        role: 'agent',
        content: response.message,
        timestamp: new Date().toISOString(),
        metadata: response.metadata,
      };

      setEntries((prev) => [
        ...prev,
        {
          message: agentMsg,
          properties: response.properties,
          metadata: response.metadata as Record<string, unknown> | undefined,
        },
      ]);

      await refreshSessions();

      if (response.actions_taken) {
        for (const action of response.actions_taken) {
          if (action.toLowerCase().includes('lead')) {
            showNotification('✅ Lead Created Successfully');
          }
          if (action.toLowerCase().includes('visit')) {
            showNotification('📅 Site Visit Booked!');
          }
          if (action.toLowerCase().includes('schedule')) {
            showNotification('⏰ Scheduled in PONDO Automations!');
          }
        }
      }
      if (response.lead_update) {
        showNotification('✅ Lead Updated');
      }
      if (
        response.metadata?.whatsapp_action === 'KILL_SWITCH_ACTIVATED' ||
        response.metadata?.whatsapp_action === 'KILL_SWITCH_DEACTIVATED'
      ) {
        window.dispatchEvent(new CustomEvent('pondo-kill-switch-changed'));
      }
    } catch (err) {
      const detail = err instanceof Error ? err.message : 'Unable to reach PONDO server.';
      const errorMsg: Message = {
        id: `error-${Date.now()}`,
        role: 'agent',
        content: `Unable to send message: ${detail}`,
        timestamp: new Date().toISOString(),
      };
      setEntries((prev) => [...prev, { message: errorMsg }]);
    } finally {
      setIsTyping(false);
    }
  };

  useEffect(() => {
    handleSendRef.current = handleSend;
  });

  const handleBookVisit = (property: Property) => {
    handleSend(`Book a site visit for ${property.name} this Saturday`);
  };

  if (restoring && entries.length === 0) return <ViewSkeleton view="chat" />;

  const HistorySidebarContent = (
    <div className="flex flex-col h-full">
      <div className="flex min-h-14 items-center justify-between gap-2 border-b border-bronze px-3 py-2">
        <div className="flex items-center gap-1.5 min-w-0">
          <History className="w-4 h-4 text-brand-500 shrink-0" />
          <span className="truncate text-sm font-semibold text-ivory">
            Chat history
          </span>
        </div>
        <div className="flex items-center gap-1">
          <motion.button
            whileHover={{ scale: 1.03 }}
            whileTap={{ scale: 0.96 }}
            type="button"
            onClick={startDraftCanvas}
            className="inline-flex items-center gap-1 rounded-lg bg-brand-500 px-3 py-1.5 text-xs font-semibold text-ink hover:bg-brand-hover transition-colors"
            title="Start New Chat"
          >
            <MessageSquarePlus className="w-3 h-3" />
            New
          </motion.button>
          {mobileHistoryOpen && (
            <button
              type="button"
              onClick={() => setMobileHistoryOpen(false)}
              aria-label="Close history panel"
              className="md:hidden p-1 text-ivory-muted hover:text-ivory"
            >
              <X className="w-4 h-4" />
            </button>
          )}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-2 space-y-1">
        {sessions.length === 0 ? (
          <div className="text-center px-3 py-6 space-y-1.5">
            <Sparkles className="w-5 h-5 text-brand-500/70 mx-auto" />
            <p className="text-xs text-ivory-muted">
              Your previous conversations will appear here after your first message.
            </p>
          </div>
        ) : (
          sessions.map((s) => {
            const active = s.id === conversationId;
            return (
              <motion.div
                key={s.id}
                layout="position"
                whileHover={{ x: 2 }}
                transition={{ duration: 0.16, ease: 'easeOut' }}
                className={`group relative rounded-xl border transition-colors ${
                  active
                    ? 'border-brand-500/60 bg-brand-100/60 shadow-sm'
                    : 'border-transparent hover:border-bronze-faint hover:bg-canvas-soft/60'
                }`}
              >
                <button type="button" onClick={() => void loadPreviousChat(s.id)} aria-current={active || undefined} title={s.title} className="block w-full rounded-xl p-3 pr-11 text-left">
                  <span className="flex items-start gap-1.5">
                    <MessageSquare className="mt-0.5 h-3.5 w-3.5 text-brand-700 shrink-0" />
                    <span className="min-w-0 flex-1 line-clamp-2 break-words text-[13px] font-semibold leading-snug text-ivory">
                      {s.title}
                    </span>
                  </span>
                  {s.preview && (
                    <span className="mt-1 line-clamp-2 break-words text-xs leading-snug text-ivory-muted">
                      {s.preview}
                    </span>
                  )}
                  <span className="mt-1.5 block text-xs text-ivory-muted">
                    {s.message_count} msgs
                    {s.updated_at
                      ? ` · ${new Date(/(?:Z|[+-]\d{2}:?\d{2})$/i.test(s.updated_at) ? s.updated_at : `${s.updated_at}Z`).toLocaleDateString()}`
                      : ''}
                  </span>
                </button>
                <button type="button" onClick={(e) => void handleDeleteChat(e, s.id)} aria-label={`Delete chat: ${s.title}`} className="absolute right-1 top-1 grid place-items-center rounded-lg text-ivory-muted hover:bg-danger-100 hover:text-danger-700">
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </motion.div>
            );
          })
        )}
      </div>
    </div>
  );

  return (
    <div className="flex h-full min-w-0 gap-3">
      {/* Desktop Previous Chats Sidebar */}
      {historyOpen && (
        <aside className="hidden w-64 shrink-0 flex-col overflow-hidden rounded-2xl border border-bronze bg-canvas-overlay md:flex lg:w-72">
          {HistorySidebarContent}
        </aside>
      )}

      {/* Mobile Previous Chats Overlay */}
      <AnimatePresence>
        {mobileHistoryOpen && (
          <ModalSurface label="Chat history" onClose={() => setMobileHistoryOpen(false)} dismissAt="(min-width: 768px)">
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.18 }}
              className="fixed inset-0 z-50 bg-ink/40 backdrop-blur-sm md:hidden flex"
            >
              <motion.div
                initial={{ x: -24 }}
                animate={{ x: 0 }}
                exit={{ x: -24 }}
                transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
                className="w-72 max-w-[85vw] h-full bg-canvas-overlay border-r border-bronze"
              >
                {HistorySidebarContent}
              </motion.div>
              <button
                type="button"
                aria-label="Close chat history"
                tabIndex={-1}
                className="flex-1"
                onClick={() => setMobileHistoryOpen(false)}
              />
            </motion.div>
          </ModalSurface>
        )}
      </AnimatePresence>

      {/* Main Chat Column */}
      <div className="flex h-full min-w-0 flex-1 flex-col rounded-2xl border border-bronze bg-canvas-soft shadow-card">
        {/* Header */}
        <div className="flex flex-wrap items-center gap-2 border-b border-bronze px-3 py-3 sm:px-4">
          <div className="w-10 h-10 rounded-full bg-gradient-to-br from-[#F0C273] to-[#D9A24A] flex items-center justify-center shrink-0 shadow-sm">
            <Bot className="h-5 w-5 text-ink" />
          </div>
          <div className="flex-1 min-w-[88px]">
            <h1 className="font-semibold text-ivory text-lg leading-tight whitespace-nowrap">
              PONDO AI
            </h1>
            <p className="hidden text-xs text-ivory-muted xl:block">
              Adaptive Operator &amp; Business Assistant
            </p>
          </div>
          <motion.button
            whileHover={{ scale: 1.02 }}
            whileTap={{ scale: 0.97 }}
            type="button"
            onClick={() => {
              if (window.innerWidth < 768) {
                setMobileHistoryOpen(true);
              } else {
                setHistoryOpen((prev) => !prev);
              }
            }}
            aria-pressed={historyOpen}
            className={`shrink-0 whitespace-nowrap inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium text-ivory transition-colors ${
              historyOpen
                ? 'border-bronze bg-canvas-raised md:bg-brand-50 md:border-brand-400/60'
                : 'border-bronze bg-canvas-overlay hover:border-brand-500/60'
            }`}
          >
            <History className="w-3.5 h-3.5 text-brand-700" />
            <span>History ({sessions.length})</span>
          </motion.button>
          <motion.button
            whileHover={{ scale: 1.02 }}
            whileTap={{ scale: 0.97 }}
            type="button"
            onClick={startDraftCanvas}
            className={`${historyOpen ? 'hidden sm:inline-flex md:hidden' : 'hidden sm:inline-flex'} shrink-0 whitespace-nowrap items-center gap-1 rounded-full border border-bronze bg-canvas-overlay px-2.5 py-1 text-xs font-medium text-ivory hover:border-brand-500/60 transition-colors`}
          >
            <MessageSquarePlus className="w-3.5 h-3.5 text-brand-700" />
            <span>
              New<span className="hidden xl:inline"> Chat</span>
            </span>
          </motion.button>
          {waStatusLoaded && (
            waStatus?.connected ? (
              <div
                title="WhatsApp connected"
                className="flex max-w-full items-center gap-1.5 rounded-full border border-success-600/40 bg-success-100 px-2.5 py-1 text-xs font-medium text-success-700"
              >
                <MessageCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span className="truncate tabular-nums">
                  {waStatus.display_phone_number ? `WhatsApp · ${waStatus.display_phone_number}` : 'WhatsApp'}
                </span>
              </div>
            ) : waStatus?.status === 'reconnecting' ? (
              <div
                role="status"
                title="Reconnecting to WhatsApp…"
                className="flex max-w-full items-center gap-1.5 rounded-full border border-warning-600/45 bg-warning-100 px-2.5 py-1 text-xs font-medium text-warning-700"
              >
                <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" aria-hidden="true" />
                <span className="whitespace-nowrap">Reconnecting…</span>
              </div>
            ) : onNavigate ? (
              <button
                type="button"
                onClick={() => onNavigate('connectors')}
                title="Connect WhatsApp in Connectors"
                className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-bronze bg-canvas-raised px-2.5 py-1 text-xs font-medium text-ivory-muted transition-colors hover:border-brand-600 hover:text-ivory"
              >
                <MessageCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span className="truncate">WhatsApp not connected</span>
              </button>
            ) : (
              <div
                title="WhatsApp not connected"
                className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-bronze bg-canvas-raised px-2.5 py-1 text-xs font-medium text-ivory-muted"
              >
                <MessageCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span className="truncate">WhatsApp not connected</span>
              </div>
            )
          )}
        </div>

        {/* Notification Toast */}
        <AnimatePresence>
          {notification && (
            <motion.div
              role="status"
              aria-live="polite"
              aria-atomic="true"
              initial={{ opacity: 0, y: -14, scale: 0.96 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: -12, scale: 0.96 }}
              transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
              className="fixed top-16 sm:top-20 left-1/2 -translate-x-1/2 z-50 w-max max-w-[calc(100vw-2rem)] bg-canvas-raised border border-bronze shadow-card rounded-xl px-4 py-2.5 flex items-center gap-2"
            >
              {notification.includes('Lead') && (
                <UserPlus className="h-4 w-4 text-success-500" />
              )}
              {notification.includes('Visit') && (
                <CalendarCheck className="h-4 w-4 text-brand-400" />
              )}
              <span className="min-w-0 break-words text-sm font-medium text-ivory">
                {notification}
              </span>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Messages */}
        <div
          ref={scrollRef}
          role="log"
          aria-label="Conversation messages"
          className="min-h-0 flex-1 space-y-2 overflow-y-auto bg-canvas/55 py-4"
        >
          {entries.map((entry) => (
            <div key={entry.message.id} className="mx-auto max-w-4xl">
              <ChatMessage message={entry.message}>
                <Evidence value={entry.metadata?.knowledge} />
                {entry.properties && entry.properties.length > 0 && (
                  <div className="grid grid-cols-1 gap-2.5 mt-1">
                    {entry.properties.map((prop) => (
                      <PropertyCard
                        key={prop.id}
                        property={prop}
                        matchScore={
                          entry.metadata?.match_scores
                            ? (entry.metadata.match_scores as Record<string, number>)[prop.id]
                            : undefined
                        }
                        emiEstimate={
                          entry.metadata?.emi_estimates
                            ? (entry.metadata.emi_estimates as Record<string, string>)[prop.id]
                            : undefined
                        }
                        onBookVisit={handleBookVisit}
                      />
                    ))}
                  </div>
                )}
              </ChatMessage>
            </div>
          ))}

          {isTyping && <TypingIndicator />}
        </div>

        {/* Input */}
        <ChatInput
          onSend={handleSend}
          disabled={isTyping}
          quickReplies={quickReplies}
          onNavigate={onNavigate}
        />
      </div>
    </div>
  );
}
