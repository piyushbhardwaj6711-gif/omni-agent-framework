import { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import {
  AlertCircle,
  ArrowLeft,
  Bot,
  Check,
  CheckCheck,
  FileText,
  Loader2,
  MessageCircle,
  PauseCircle,
  Play,
  Send,
  UserCheck,
  XCircle,
} from 'lucide-react';
import type {
  WhatsAppConversation,
  WhatsAppMessageItem,
  WhatsAppTemplateItem,
} from '../../services/connectorTypes';

interface MessageViewProps {
  conversation: WhatsAppConversation | null;
  messages: WhatsAppMessageItem[];
  templates: WhatsAppTemplateItem[];
  loading: boolean;
  sending: boolean;
  /** Returns to the conversation list on phones. */
  onBack?: () => void;
  /** Opens customer context & execution history below lg. */
  onOpenDetails?: () => void;
  onSendMessage: (text: string) => Promise<void>;
  onSendTemplate: (templateName: string, languageCode: string) => Promise<void>;
  onHandoffToHuman: () => Promise<void>;
  onResumeAI: () => Promise<void>;
  onPauseAI: () => Promise<void>;
  onCloseConversation: () => Promise<void>;
}

function DeliveryIcon({ status }: { status: string }) {
  if (status === 'read') {
    return <CheckCheck className="w-3 h-3 text-sky-400" aria-label="Read" />;
  }
  if (status === 'delivered') {
    return <CheckCheck className="w-3 h-3 text-ivory-faint" aria-label="Delivered" />;
  }
  if (status === 'failed') {
    return <AlertCircle className="w-3 h-3 text-danger-400" aria-label="Failed" />;
  }
  return <Check className="w-3 h-3 text-ivory-faint" aria-label="Sent" />;
}

export default function MessageView({
  conversation,
  messages,
  templates,
  loading,
  sending,
  onBack,
  onOpenDetails,
  onSendMessage,
  onSendTemplate,
  onHandoffToHuman,
  onResumeAI,
  onPauseAI,
  onCloseConversation,
}: MessageViewProps) {
  const [draft, setDraft] = useState('');
  const [showTemplates, setShowTemplates] = useState(false);
  const [selectedTpl, setSelectedTpl] = useState('');
  const [actionBusy, setActionBusy] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    bottomRef.current?.scrollIntoView({ behavior: reducedMotion ? 'instant' : 'smooth' });
  }, [messages.length, conversation?.id]);

  if (!conversation) {
    return (
      <section className="flex-1 flex flex-col items-center justify-center p-8 text-center bg-canvas-overlay/30">
        <span className="w-12 h-12 rounded-2xl border border-bronze bg-canvas-raised flex items-center justify-center mb-3">
          <MessageCircle className="w-6 h-6 text-brand-500" />
        </span>
        <h2 className="text-sm font-semibold text-ivory">
          Select a WhatsApp conversation
        </h2>
        <p className="mt-1 max-w-xs text-xs text-ivory-muted">
          Monitor live AI agent conversations, review tool executions, or take
          over directly as a human operator.
        </p>
      </section>
    );
  }

  const handleSend = async () => {
    const trimmed = draft.trim();
    if (!trimmed || sending) return;
    setDraft('');
    await onSendMessage(trimmed);
  };

  const handleSendTemplate = async () => {
    if (!selectedTpl || sending) return;
    const tpl = templates.find((t) => t.name === selectedTpl);
    await onSendTemplate(selectedTpl, tpl?.language || 'en_US');
    setShowTemplates(false);
    setSelectedTpl('');
  };

  const runAction = async (fn: () => Promise<void>) => {
    setActionBusy(true);
    try {
      await fn();
    } finally {
      setActionBusy(false);
    }
  };

  const isHuman = conversation.handler_type === 'human';
  const isPaused = conversation.handler_type === 'paused' || conversation.status === 'closed';

  return (
    <section className="flex-1 flex flex-col min-w-0 h-full bg-canvas-overlay/30">
      {/* Header + Handoff Controls */}
      <header className="px-3 sm:px-4 py-2 sm:py-3 border-b border-bronze-faint bg-canvas-soft/80 flex flex-wrap items-center justify-between gap-2 sm:gap-3">
        <div className="flex min-w-0 flex-1 items-center gap-2">
          <button
            type="button"
            onClick={onBack}
            aria-label="Back to conversations"
            className="md:hidden min-w-[44px] min-h-[44px] flex items-center justify-center p-2 -ml-1 shrink-0 rounded-lg border border-bronze text-ivory-muted hover:text-ivory hover:bg-canvas-raised transition-colors"
          >
            <ArrowLeft className="w-4 h-4" />
          </button>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-sm font-semibold text-ivory truncate">
                {conversation.customer_name || conversation.customer_phone}
              </h2>
              <motion.span
                key={`${conversation.id}-${conversation.handler_type}-${conversation.status}`}
                initial={{ opacity: 0, scale: 0.97 }}
                animate={{ opacity: 1, scale: 1 }}
                transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
                className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium uppercase tracking-wider ${
                  isHuman
                    ? 'border-warning-600/40 bg-warning-100/50 text-warning-400'
                    : isPaused
                      ? 'border-bronze bg-canvas-raised text-ivory-muted'
                      : 'border-success-600/40 bg-success-100/50 text-success-400'
                }`}
              >
                {isHuman ? (
                  <>
                    <UserCheck className="w-3 h-3" />
                    Human Handling
                  </>
                ) : conversation.status === 'closed' ? (
                  'Closed'
                ) : isPaused ? (
                  'AI Paused'
                ) : (
                  <>
                    <Bot className="w-3 h-3" />
                    AI Active
                  </>
                )}
              </motion.span>
            </div>
            <p className="text-[11px] text-ivory-faint mt-0.5 break-words">
              +{conversation.customer_phone.replace(/^\+/, '')} · Agent:{' '}
              {conversation.agent_name || 'PONDO AI Sales Agent'}
            </p>
          </div>
        </div>

        {/* Handoff Action Buttons */}
        <div className="flex w-full flex-wrap items-center gap-1.5 md:w-auto md:justify-end">
          {!isHuman && (
            <button
              type="button"
              disabled={actionBusy}
              onClick={() => void runAction(onHandoffToHuman)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-warning-600/40 bg-warning-100/30 px-2.5 py-1.5 text-[11px] font-medium text-warning-400 hover:bg-warning-100/50 disabled:opacity-40 transition-colors"
            >
              <UserCheck className="w-3.5 h-3.5" />
              <span className="sm:hidden">Take Over</span>
              <span className="hidden sm:inline">Take Over (Pause AI)</span>
            </button>
          )}

          {(isHuman || isPaused) && (
            <button
              type="button"
              disabled={actionBusy}
              onClick={() => void runAction(onResumeAI)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-success-600/40 bg-success-100/30 px-2.5 py-1.5 text-[11px] font-medium text-success-400 hover:bg-success-100/50 disabled:opacity-40 transition-colors"
            >
              <Play className="w-3.5 h-3.5" />
              Return to AI
            </button>
          )}

          {conversation.handler_type === 'ai' && (
            <button
              type="button"
              disabled={actionBusy}
              onClick={() => void runAction(onPauseAI)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-bronze px-2.5 py-1.5 text-[11px] text-ivory-muted hover:text-ivory hover:border-bronze-light disabled:opacity-40 transition-colors"
            >
              <PauseCircle className="w-3.5 h-3.5" />
              Pause AI
            </button>
          )}

          {conversation.status !== 'closed' && (
            <button
              type="button"
              disabled={actionBusy}
              onClick={() => void runAction(onCloseConversation)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-bronze px-2.5 py-1.5 text-[11px] text-ivory-faint hover:text-ivory hover:border-bronze-light disabled:opacity-40 transition-colors"
            >
              <XCircle className="w-3.5 h-3.5" />
              Close
            </button>
          )}

          {onOpenDetails && (
            <button
              type="button"
              onClick={onOpenDetails}
              className="inline-flex items-center gap-1.5 rounded-lg border border-bronze px-2.5 py-1.5 text-xs font-medium text-ivory-muted transition-colors hover:border-bronze-light hover:text-ivory xl:hidden"
            >
              Details
            </button>
          )}
        </div>
      </header>

      {/* Human handoff banner */}
      <AnimatePresence initial={false}>
        {isHuman && (
          <motion.div
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
            className="px-4 py-2 bg-warning-100/30 border-b border-warning-600/30 flex items-center justify-between text-[11px] text-warning-400"
          >
            <span className="min-w-0 break-words">
              AI automation is paused on this thread so your reply won&apos;t
              conflict with automated messages.
            </span>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Message Stream */}
      <div className="flex-1 min-h-0 overflow-y-auto p-3 sm:p-4 space-y-3">
        {loading && messages.length === 0 ? (
          <div className="flex items-center justify-center h-full text-xs text-ivory-faint gap-2">
            <Loader2 className="w-4 h-4 animate-spin text-brand-500" />
            Loading message history…
          </div>
        ) : messages.length === 0 ? (
          <div className="text-center text-xs text-ivory-faint py-12">
            No messages recorded yet.
          </div>
        ) : (
          messages.map((msg) => {
            const outbound = msg.direction === 'outbound';
            const isAi = msg.sender_type === 'ai';
            return (
              <motion.div
                key={msg.id}
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.26, ease: [0.22, 1, 0.36, 1] }}
                className={`flex flex-col ${outbound ? 'items-end' : 'items-start'}`}
              >
                <div
                  className={`max-w-[85%] sm:max-w-[78%] min-w-0 rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed whitespace-pre-wrap break-words border ${
                    outbound
                      ? 'bg-brand-100/80 border-brand-500/30 text-ivory rounded-br-sm'
                      : 'bg-canvas-overlay border-bronze text-ivory rounded-bl-sm'
                  }`}
                >
                  {outbound && (
                    <div className="mb-1 flex items-center gap-1 text-[10px] font-medium text-ivory-faint">
                      {isAi ? (
                        <>
                          <Bot className="w-3 h-3 text-brand-500" />
                          <span>{msg.agent_name || 'PONDO AI'}</span>
                        </>
                      ) : (
                        <>
                          <UserCheck className="w-3 h-3 text-warning-400" />
                          <span>Human Operator</span>
                        </>
                      )}
                    </div>
                  )}

                  <p>{msg.body}</p>

                  {msg.status === 'failed' && msg.error_message && (
                    <p className="mt-1.5 text-[10px] text-danger-400">
                      Delivery error: {msg.error_message}
                    </p>
                  )}

                  <div className="mt-1.5 flex items-center justify-end gap-1.5 text-[10px] text-ivory-faint">
                    <span>
                      {msg.created_at
                        ? new Date(msg.created_at).toLocaleTimeString([], {
                            hour: '2-digit',
                            minute: '2-digit',
                          })
                        : ''}
                    </span>
                    {outbound && <DeliveryIcon status={msg.status} />}
                  </div>
                </div>
              </motion.div>
            );
          })
        )}
        <div ref={bottomRef} />
      </div>

      {/* Template Quick-Drawer */}
      {showTemplates && (
        <div className="px-3 sm:px-4 py-2.5 border-t border-bronze-faint bg-canvas-soft flex flex-wrap items-center gap-2">
          <span className="text-[11px] font-medium text-ivory-muted">
            Approved Template:
          </span>
          {templates.length > 0 ? (
            <select
              aria-label="Approved template"
              value={selectedTpl}
              onChange={(e) => setSelectedTpl(e.target.value)}
              className="min-w-0 max-w-full rounded-lg border border-bronze bg-canvas-overlay px-2.5 py-1 text-base sm:text-xs text-ivory outline-none focus:border-brand-500"
            >
              <option value="">Choose template…</option>
              {templates.map((t) => (
                <option key={`${t.name}-${t.language}`} value={t.name}>
                  {t.name} ({t.language}) — {t.status}
                </option>
              ))}
            </select>
          ) : (
            <input
              type="text"
              name="pondo_whatsapp_template_name"
              autoComplete="off"
              autoCorrect="off"
              autoCapitalize="none"
              spellCheck={false}
              data-lpignore="true"
              data-1p-ignore="true"
              data-bwignore="true"
              data-form-type="other"
              placeholder="e.g. hello_world"
              aria-label="Approved template"
              value={selectedTpl}
              onChange={(e) => setSelectedTpl(e.target.value)}
              className="min-w-0 max-w-full flex-1 rounded-lg border border-bronze bg-canvas-overlay px-2.5 py-1 text-base sm:text-xs text-ivory outline-none focus:border-brand-500"
            />
          )}
          <button
            type="button"
            disabled={!selectedTpl || sending}
            onClick={() => void handleSendTemplate()}
            className="shrink-0 rounded-lg bg-brand-500 px-3 py-1 text-[11px] font-medium text-ivory hover:bg-brand-600 disabled:opacity-40"
          >
            Send Template
          </button>
        </div>
      )}

      {/* Human Operator Composer */}
      <footer className="p-2.5 sm:p-3 pb-[max(0.625rem,env(safe-area-inset-bottom))] border-t border-bronze-faint bg-canvas-soft/80">
        <div className="flex items-end gap-2">
          <button
            type="button"
            title="Send approved WhatsApp template"
            aria-expanded={showTemplates}
            onClick={() => setShowTemplates((v) => !v)}
            className={`shrink-0 flex items-center justify-center p-2 rounded-xl border transition-colors ${
              showTemplates
                ? 'border-brand-500 bg-brand-500/15 text-ivory'
                : 'border-bronze text-ivory-muted hover:text-ivory'
            }`}
          >
            <FileText className="w-4 h-4" />
          </button>

          <textarea
            rows={1}
            aria-label="Reply to conversation"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                void handleSend();
              }
            }}
            placeholder={
              isHuman
                ? 'Reply as human operator…'
                : 'Write a manual reply…'
            }
            className="min-w-0 flex-1 resize-none rounded-xl border border-bronze bg-canvas-overlay px-3.5 py-2.5 sm:py-2 text-base sm:text-xs text-ivory placeholder:text-ivory-faint outline-none focus:border-brand-500 transition-colors"
          />

          <button
            type="button"
            disabled={!draft.trim() || sending}
            onClick={() => void handleSend()}
            aria-label="Send message"
            className="shrink-0 inline-flex items-center justify-center gap-1.5 rounded-xl bg-brand-500 px-3 sm:px-4 py-2 text-xs font-medium text-ivory hover:bg-brand-600 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
          >
            {sending ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <Send className="w-3.5 h-3.5" />
            )}
            <span className="hidden sm:inline">Send</span>
          </button>
        </div>
      </footer>
    </section>
  );
}
