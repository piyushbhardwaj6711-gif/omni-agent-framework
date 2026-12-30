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
  ShieldAlert,
  UserCheck,
  XCircle,
} from 'lucide-react';
import type {
  AgentExecutionRecord,
  CustomerIntelligenceReport,
  WhatsAppConversation,
  WhatsAppMessageItem,
  WhatsAppTemplateItem,
} from '../../services/connectorTypes';
import { getConversationComplianceState } from './optOutHelpers';
import { formatDealPrice } from '../../domains/real-estate/utils';

import { api } from '../../services/api';
interface MessageViewProps {
  conversation: WhatsAppConversation | null;
  report?: CustomerIntelligenceReport | null;
  messages: WhatsAppMessageItem[];
  executions?: AgentExecutionRecord[];
  templates: WhatsAppTemplateItem[];
  allowTemplates: boolean;
  workspaceHold: boolean;
  automationPaused: boolean;
  simulated: boolean;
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
  if (status === 'read' || status === 'replied') {
    return <CheckCheck className="w-3.5 h-3.5 text-sky-700" aria-label="Read" />;
  }
  if (status === 'delivered') {
    return <CheckCheck className="w-3.5 h-3.5 text-ivory-muted" aria-label="Delivered" />;
  }
  if (status === 'unknown') return <strong className="text-danger-700">UNKNOWN</strong>;
  if (status === 'failed') {
    return <AlertCircle className="w-3.5 h-3.5 text-danger-700" aria-label="Failed" />;
  }
  return <Check className="w-3.5 h-3.5 text-ivory-muted" aria-label="Sent" />;
}

export default function MessageView({
  conversation,
  report,
  messages,
  executions,
  templates,
  allowTemplates,
  workspaceHold,
  automationPaused,
  simulated,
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
  const streamRef = useRef<HTMLDivElement>(null);
  const inFlight = useRef(false);
  const [notice, setNotice] = useState<{ error: boolean; text: string } | null>(null);

  useEffect(() => {
    const el = streamRef.current;
    if (!el) return;
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    el.scrollTo({ top: el.scrollHeight, behavior: reducedMotion ? 'instant' : 'smooth' });
  }, [messages[messages.length - 1]?.id, conversation?.id]);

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

  const send = async (template: boolean) => {
    const trimmed = draft.trim();
    if (blocked || actionBusy || sending || inFlight.current || !(template ? selectedTpl : trimmed)) return;
    inFlight.current = true;
    setNotice(null);
    try {
      if (template) {
        const tpl = templates.find(t => t.name + '/' + t.language === selectedTpl);
        await onSendTemplate(tpl?.name ?? selectedTpl, tpl?.language || 'en_US');
        setShowTemplates(false);
        setSelectedTpl('');
      } else {
        await onSendMessage(trimmed);
        setDraft('');
      }
      setNotice({ error: false, text: simulated ? 'Simulation complete. No live message sent.' : 'Accepted by WhatsApp. Delivery pending.' });
    } catch (error) {
      setNotice({ error: true, text: error instanceof Error ? error.message : 'Check your WhatsApp connection and try again.' });
    } finally {
      inFlight.current = false;
    }
  };

  const runAction = async (fn: () => Promise<void>) => {
    setActionBusy(true);
    setNotice(null);
    try {
      await fn();
    } catch (error) {
      setNotice({
        error: true,
        text: error instanceof Error ? error.message : 'Unable to update conversation state.',
      });
    } finally {
      setActionBusy(false);
    }
  };

  const compliance = getConversationComplianceState(conversation, report, messages, executions);
  const isClosed = conversation.status === 'closed';
  const blocked = workspaceHold || compliance.isOptedOut || conversation.unknown_delivery || isClosed;
  const aiHeld = blocked || automationPaused;
  const isHuman =
    conversation.handler_type === 'human' &&
    !compliance.isOptedOut &&
    !compliance.isServerPaused &&
    !isClosed;
  const isPaused =
    !isClosed &&
    !compliance.isOptedOut &&
    (compliance.isServerPaused || conversation.handler_type === 'paused');

  return (
    <section className="flex-1 flex flex-col min-w-0 h-full bg-canvas-overlay/30">
      {/* Header + Handoff Controls */}
      <header className="px-3 sm:px-4 py-2 border-b border-bronze-faint bg-canvas-soft/90 flex flex-col gap-1.5 xl:flex-row xl:items-center xl:justify-between">
        <div className="flex min-w-0 items-start gap-2">
          <button
            type="button"
            onClick={onBack}
            aria-label="Back to conversations"
            className="md:hidden min-w-[44px] min-h-[44px] flex items-center justify-center p-2 -ml-1 shrink-0 rounded-lg border border-bronze text-ivory-muted hover:text-ivory hover:bg-canvas-raised transition-colors"
          >
            <ArrowLeft className="w-4 h-4" />
          </button>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-1.5">
              <h2 className="text-base font-semibold text-ivory break-words">
                {conversation.customer_name || conversation.customer_phone}
              </h2>
              <motion.span
                key={`${conversation.id}-${conversation.handler_type}-${conversation.status}-${compliance.isOptedOut}`}
                initial={{ opacity: 0, scale: 0.97 }}
                animate={{ opacity: 1, scale: 1 }}
                transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
                className={`inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full border px-2.5 py-0.5 text-xs font-semibold uppercase tracking-wide ${
                  compliance.isOptedOut
                    ? 'border-danger-600/50 bg-danger-100 text-danger-700'
                    : isClosed
                      ? 'border-bronze bg-canvas-raised text-ivory-muted'
                      : isPaused || aiHeld
                        ? 'border-warning-600/45 bg-warning-100 text-warning-700'
                        : isHuman
                          ? 'border-warning-600/45 bg-warning-100 text-warning-700'
                          : 'border-success-600/45 bg-success-100 text-success-700'
                }`}
              >
                {compliance.isOptedOut ? (
                  <>
                    <ShieldAlert className="w-3.5 h-3.5" />
                    Opted Out (STOP)
                  </>
                ) : isClosed ? (
                  'Closed'
                ) : isPaused || (aiHeld && !isHuman) ? (
                  <>
                    <PauseCircle className="w-3.5 h-3.5" />
                    AI paused
                  </>
                ) : isHuman ? (
                  <>
                    <UserCheck className="w-3.5 h-3.5" />
                    Human Handling
                  </>
                ) : (
                  <>
                    <Bot className="w-3.5 h-3.5" />
                    AI Active
                  </>
                )}
              </motion.span>
              {(compliance.isOptedOut || compliance.isServerPaused) && (
                <span className="inline-flex shrink-0 items-center whitespace-nowrap rounded-full border border-bronze bg-canvas-raised px-2.5 py-0.5 text-xs font-medium text-ivory-muted">
                  Server: {conversation.status} · {conversation.handler_type}
                </span>
              )}
            </div>
            <p className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-ivory-muted">
              <span className="whitespace-nowrap font-mono tabular-nums">
                +{conversation.customer_phone.replace(/^\+/, '')}
              </span>
              <span aria-hidden>·</span>
              <span>Agent: {conversation.agent_name || 'PONDO AI Sales Agent'}</span>
            </p>
          </div>
        </div>

        {/* Handoff Action Buttons + Collapsed Profile Trigger */}
        <div className="flex flex-wrap items-center gap-1.5 xl:shrink-0 xl:justify-end">
          {!compliance.isOptedOut && !isClosed && !isHuman && !isPaused && (
            <button
              type="button"
              disabled={actionBusy}
              title="Take over conversation and pause AI"
              onClick={() => void runAction(onHandoffToHuman)}
              className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg border border-warning-600/45 bg-warning-100/75 px-3 py-1.5 text-xs font-semibold text-warning-700 hover:bg-warning-100 disabled:opacity-40 transition-colors"
            >
              <UserCheck className="w-3.5 h-3.5" />
              <span>Take Over</span>
            </button>
          )}

          {!automationPaused && !workspaceHold && !conversation.unknown_delivery && !compliance.isOptedOut && (isHuman || isPaused || isClosed) && (
            <button
              type="button"
              disabled={actionBusy}
              onClick={() => void runAction(onResumeAI)}
              className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg border border-success-600/45 bg-success-100/75 px-3 py-1.5 text-xs font-semibold text-success-700 hover:bg-success-100 disabled:opacity-40 transition-colors"
            >
              <Play className="w-3.5 h-3.5" />
              Return to AI
            </button>
          )}

          {compliance.isOptedOut && (
            <span className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg border border-danger-500/40 bg-danger-100/70 px-3 py-1.5 text-xs font-semibold text-danger-700">
              <ShieldAlert className="w-3.5 h-3.5 shrink-0" />
              AI resumption blocked (opt-out)
            </span>
          )}

          {!compliance.isOptedOut && !isClosed && conversation.handler_type === 'ai' && (
            <button
              type="button"
              disabled={actionBusy}
              onClick={() => void runAction(onPauseAI)}
              className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg border border-bronze bg-canvas-overlay px-3 py-1.5 text-xs font-medium text-ivory-muted hover:text-ivory hover:border-bronze-light disabled:opacity-40 transition-colors"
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
              className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg border border-bronze bg-canvas-overlay px-3 py-1.5 text-xs font-medium text-ivory-muted hover:text-ivory hover:border-bronze-light disabled:opacity-40 transition-colors"
            >
              <XCircle className="w-3.5 h-3.5" />
              Close
            </button>
          )}

          {onOpenDetails && (compliance.isOptedOut || (!conversation.active_deal && !report)) && (
            <button
              type="button"
              onClick={onOpenDetails}
              className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg border border-bronze bg-canvas-overlay px-3 py-1.5 text-xs font-semibold text-ivory hover:border-brand-600 transition-colors xl:hidden"
            >
              Lead &amp; Deal Context
            </button>
          )}
        </div>
      </header>

      {/* Compliance / Handoff Banner */}
      <AnimatePresence initial={false}>
        {compliance.isOptedOut ? (
          <motion.div
            role="alert"
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
            className="px-3.5 py-2 bg-danger-100/80 border-b border-danger-500/40 flex items-start gap-2 text-xs text-danger-700"
          >
            <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5" />
            <p className="min-w-0 leading-snug">
              <strong>Opted out.</strong> Do not contact this customer.
            </p>
          </motion.div>
        ) : compliance.isServerPaused ? (
          <motion.div
            role="status"
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
            className="px-4 py-2 bg-warning-100/70 border-b border-warning-600/35 flex items-center justify-between text-xs font-medium text-warning-700"
          >
            <span className="min-w-0 break-words">
              Chat paused. Review before returning control to AI.
            </span>
          </motion.div>
        ) : isHuman ? (
          <motion.div
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
            className="px-4 py-2 bg-warning-100/60 border-b border-warning-600/35 flex items-center justify-between text-xs font-medium text-warning-700"
          >
            <span className="min-w-0 break-words">
              Human handoff · Automatic replies are off in this chat.
            </span>
          </motion.div>
        ) : null}
      </AnimatePresence>

      {/* Compact Lead & Deal Context Strip — keeps deal/intent context concise without crowding message viewport */}
      {!compliance.isOptedOut && (conversation.active_deal || report) && (
        <div className="px-3 sm:px-4 py-1.5 border-b border-bronze-faint bg-canvas-raised/70 flex items-center justify-between gap-2 text-xs">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 min-w-0">
            {report && (
              <span className="text-ivory-muted truncate">
                <strong className="text-ivory capitalize">{report.interest_level?.replace('_', ' ') || 'Unknown'}</strong>
                {' · '}
                {report.detected_intent}
                {report.communication_profile?.language ? ` · ${report.communication_profile.language}` : ''}
              </span>
            )}
            {conversation.active_deal && (
              <span className="font-medium text-brand-800 tabular-nums break-words sm:truncate">
                {conversation.active_deal.title} ({conversation.active_deal.status})
                {conversation.active_deal.asking_price != null ? ` · Ask ${formatDealPrice(conversation.active_deal.asking_price, conversation.active_deal.currency)}` : ''}
                {conversation.active_deal.floor_price != null ? ` · Floor ${formatDealPrice(conversation.active_deal.floor_price, conversation.active_deal.currency)}` : ''}
              </span>
            )}
          </div>
          {onOpenDetails && (
            <button
              type="button"
              onClick={onOpenDetails}
              className="shrink-0 whitespace-nowrap font-semibold text-brand-800 underline hover:opacity-80 xl:hidden"
            >
              Full profile
            </button>
          )}
        </div>
      )}

      {/* Message Stream */}
      <div
        ref={streamRef}
        className="flex-1 min-h-[120px] overflow-y-auto p-3 sm:p-4 space-y-2.5 bg-canvas/45"
      >
        {loading && messages.length === 0 ? (
          <div className="flex items-center justify-center h-full text-sm text-ivory-muted gap-2">
            <Loader2 className="w-4 h-4 animate-spin text-brand-700" />
            Loading message history…
          </div>
        ) : messages.length === 0 ? (
          <div className="text-center text-sm text-ivory-muted py-12">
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
                transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
                className={`flex flex-col ${outbound ? 'items-end' : 'items-start'}`}
              >
                <div
                  className={`max-w-[88%] sm:max-w-[78%] min-w-0 rounded-2xl px-4 py-3 text-[15px] leading-relaxed whitespace-pre-wrap break-words border shadow-pill ${
                    outbound
                      ? 'bg-[#F7E8C8] border-brand-500/45 text-ink rounded-br-sm'
                      : 'bg-canvas-soft border-bronze text-ivory rounded-bl-sm'
                  }`}
                >
                  <div className={`mb-1 flex items-center gap-1.5 text-xs font-semibold ${outbound ? 'text-brand-800' : 'text-ivory-muted'}`}>
                    {outbound ? (
                      isAi ? (
                        <>
                          <Bot className="w-3.5 h-3.5 text-brand-800 shrink-0" />
                          <span>{msg.agent_name || 'PONDO AI'}</span>
                        </>
                      ) : (
                        <>
                          <UserCheck className="w-3.5 h-3.5 text-warning-700 shrink-0" />
                          <span>Human Operator</span>
                        </>
                      )
                    ) : (
                      <span>{conversation.customer_name || 'Customer'}</span>
                    )}
                  </div>

                  <p>{msg.body}</p>

                  {msg.status === 'failed' && msg.error_message && (
                    <p className="mt-1.5 text-xs font-medium text-danger-700">
                      Delivery error: {msg.error_message}
                    </p>
                  )}

                  <div className="mt-1.5 flex items-center justify-end gap-1.5 text-xs text-ivory-muted tabular-nums">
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
        <div aria-hidden />
      </div>

      {/* Template Quick-Drawer (suppressed when customer opted out) */}
      {allowTemplates && showTemplates && !blocked && (
        <div className="px-3 sm:px-4 py-2.5 border-t border-bronze-faint bg-canvas-soft flex flex-wrap items-center gap-2">
          <span className="text-xs font-semibold text-ivory-muted">
            Approved Template:
          </span>
          {templates.length > 0 ? (
            <select
              aria-label="Approved template"
              value={selectedTpl}
              onChange={(e) => setSelectedTpl(e.target.value)}
              className="min-w-0 max-w-full rounded-lg border border-bronze bg-canvas-overlay px-3 py-1.5 text-base sm:text-sm text-ivory outline-none focus:border-brand-600"
            >
              <option value="">Choose template…</option>
              {templates.map((t) => (
                <option key={`${t.name}-${t.language}`} value={t.name + '/' + t.language}>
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
              className="min-w-0 max-w-full flex-1 rounded-lg border border-bronze bg-canvas-overlay px-3 py-1.5 text-base sm:text-sm text-ivory outline-none focus:border-brand-600"
            />
          )}
          <button
            type="button"
            disabled={!selectedTpl || sending}
            onClick={() => void send(true)}
            className="shrink-0 rounded-lg bg-brand-500 px-3.5 py-1.5 text-xs font-semibold text-ink hover:bg-brand-hover disabled:opacity-50"
          >
            {sending ? 'Sending…' : 'Send Template'}
          </button>
        </div>
      )}

      {/* Human Operator Composer */}
      <footer className="p-2.5 sm:p-3 pb-[max(0.625rem,env(safe-area-inset-bottom))] border-t border-bronze-faint bg-canvas-soft/90">
        {conversation.unknown_delivery && <p role="alert" className="mb-2 text-sm text-danger-700 font-semibold">
          UNKNOWN delivery · Check provider history with an administrator. Do not retry.
        </p>}
        {compliance.isOptedOut && (
          <p className="mb-1.5 rounded-lg border border-danger-500/35 bg-danger-100/60 px-2.5 py-1 text-xs font-medium text-danger-700">
            All sends blocked, including manual replies.
          </p>
        )}
        {notice && <p role={notice.error ? 'alert' : 'status'} className={`mb-2 break-words text-xs font-medium ${notice.error ? 'text-danger-700' : 'text-success-700'}`}>{notice.text}</p>}
        <div className="flex items-end gap-2">
          {allowTemplates && !blocked && <button
            type="button"
            disabled={sending}
            title="Send approved WhatsApp template"
            aria-expanded={showTemplates}
            onClick={() => setShowTemplates((v) => !v)}
            className={`shrink-0 flex items-center justify-center p-2 rounded-xl border transition-colors ${
              showTemplates
                ? 'border-brand-500 bg-brand-100 text-ivory'
                : 'border-bronze bg-canvas-overlay text-ivory-muted hover:text-ivory'
            }`}
          >
            <FileText className="w-4 h-4" />
          </button>}

          {allowTemplates && !blocked && <label className="cursor-pointer rounded-xl border border-bronze px-2 py-3 text-xs font-bold">
            PDF<input type="file" className="sr-only" accept=".pdf,application/pdf" disabled={sending || actionBusy}
              onChange={async e=>{
                const file=e.target.files?.[0];e.target.value='';
                if(!file||inFlight.current||!window.confirm('Send '+file.name+' to this conversation and take over?'))return;
                setActionBusy(true);inFlight.current=true;
                try{await api.sendBrochure(conversation.id,file);setNotice({error:false,text:simulated?'Simulated PDF. No live send.':'PDF accepted by WhatsApp. AI paused.'})}
                catch(err){setNotice({error:true,text:err instanceof Error?err.message:'Check WhatsApp before retrying.'})}
                finally{inFlight.current=false;setActionBusy(false)}
              }}/>
          </label>}
          <textarea
            rows={1}
            aria-label="Reply to conversation"
            value={draft}
            disabled={sending || blocked || actionBusy}
            maxLength={4096}
            onChange={(e) => { setDraft(e.target.value); setNotice(null); }}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                void send(false);
              }
            }}
            placeholder={
              blocked
                ? 'Sending unavailable'
                : isHuman
                  ? 'Reply as human operator…'
                  : 'Write a manual reply…'
            }
            className="min-w-0 flex-1 resize-none rounded-xl border border-bronze bg-canvas-overlay px-3.5 py-2.5 sm:py-2 text-base sm:text-sm leading-snug text-ivory placeholder:text-ivory-muted outline-none focus:border-brand-600 transition-colors"
          />

          <button
            type="button"
            disabled={!draft.trim() || sending || blocked || actionBusy}
            onClick={() => void send(false)}
            aria-busy={sending}
            aria-label={sending ? 'Sending message' : 'Send message'}
            className="shrink-0 inline-flex items-center justify-center gap-1.5 rounded-xl bg-brand-500 px-3.5 sm:px-4 py-2 text-xs font-semibold text-ink hover:bg-brand-hover disabled:opacity-55 disabled:cursor-not-allowed transition-colors"
          >
            {sending ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <Send className="w-4 h-4" />
            )}
            <span className="hidden sm:inline">{sending ? 'Sending…' : 'Send'}</span>
          </button>
        </div>
      </footer>
    </section>
  );
}
