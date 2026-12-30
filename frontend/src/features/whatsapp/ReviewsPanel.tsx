import { useEffect, useMemo, useRef, useState } from 'react';
import { Check, ChevronDown, ChevronUp, Loader2, MessageCircle, Send, ShieldAlert, X } from 'lucide-react';
import { api } from '../../services/api';
import {
  getWhatsAppConversation,
  getWhatsAppConversationMessages,
} from '../../services/connectors';
import type {
  CustomerIntelligenceReport,
  WhatsAppConversation,
  WhatsAppMessageItem,
} from '../../services/connectorTypes';
import { getConversationComplianceState, phonesMatch } from './optOutHelpers';

interface OperatorQuestion {
  conversation_id: string;
  message_id: string;
  phone: string;
  name: string;
  request: string;
  previous?: string | null;
}

interface Proposal {
  id: string;
  state: string;
  phone: string;
  body: string;
  reason: string | null;
  created_at: string;
  decided_at?: string | null;
  conversation_id?: string | null;
  task_id?: string;
  batch_id?: string | null;
  is_update?: boolean;
  row_number?: number;
}

interface ReviewsPanelProps {
  conversations?: WhatsAppConversation[];
  reports?: CustomerIntelligenceReport[];
  onOpenConversation?: (conversationId: string) => void;
  onChanged?: () => void;
}

type ThreadMessagesEntry =
  | { state: 'loading' }
  | { state: 'ready'; messages: WhatsAppMessageItem[] }
  | { state: 'error' };

const button = 'inline-flex items-center justify-center gap-2 rounded-xl border border-bronze bg-canvas-overlay px-4 py-2 text-xs font-semibold text-ivory hover:border-bronze-light transition-colors disabled:opacity-50';
const failure = (e: unknown) => e instanceof Error ? e.message : 'Could not refresh reviews. Check your connection.';
const formatReviewTime = (value: string) => {
  const iso = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : value + 'Z';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? value : d.toLocaleString();
};
const stateBadge = (state: string) => {
  if (state === 'sent') return 'border-success-600/40 bg-success-100 text-success-700';
  if (state === 'rejected') return 'border-danger-600/40 bg-danger-100 text-danger-700';
  if (state === 'cancelled') return 'border-warning-600/40 bg-warning-100 text-warning-700';
  return 'border-bronze bg-canvas-raised text-ivory-muted';
};

export default function ReviewsPanel({
  conversations = [],
  reports = [],
  onOpenConversation,
  onChanged,
}: ReviewsPanelProps) {
  const [questions, setQuestions] = useState<OperatorQuestion[]>([]);
  const [items, setItems] = useState<Proposal[]>();
  const [reviewed, setReviewed] = useState<Proposal>();
  const [busy, setBusy] = useState<{ id: string; action: 'approve' | 'reject' } | null>(null);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [offline, setOffline] = useState('');
  const [version, setVersion] = useState(0);
  const [extraConvs, setExtraConvs] = useState<Record<string, WhatsAppConversation>>({});
  const [threadMessages, setThreadMessages] = useState<Record<string, ThreadMessagesEntry>>({});
  const [expandedHistory, setExpandedHistory] = useState<Record<string, boolean>>({});
  const locked = useRef(false);
  const requestedConvs = useRef<Set<string>>(new Set());

  useEffect(() => {
    let active = true;
    let timer: number;
    const refresh = async () => {
      try {
        const [next, waiting] = await Promise.all([
          api.whatsappReview<Proposal[]>(''), api.whatsappReview<OperatorQuestion[]>('/questions'),
        ]);
        if (!active) return;
        setItems(next);
        setQuestions(waiting);
        setOffline('');
      } catch (e) {
        if (active) setOffline(failure(e));
      }
      if (active) timer = window.setTimeout(refresh, document.hidden ? 15000 : 3000);
    };
    void refresh();
    return () => { active = false; window.clearTimeout(timer); };
  }, [version]);

  const convById = useMemo(() => {
    const map: Record<string, WhatsAppConversation> = { ...extraConvs };
    for (const c of conversations) {
      map[c.id] = c;
    }
    return map;
  }, [conversations, extraConvs]);

  const resolveContext = (item: Proposal) => {
    const conv =
      (item.conversation_id ? convById[item.conversation_id] : undefined) ||
      conversations.find((c) => phonesMatch(c.customer_phone, item.phone)) ||
      Object.values(extraConvs).find((c) => phonesMatch(c.customer_phone, item.phone)) ||
      null;
    const convId = item.conversation_id || conv?.id || null;
    const report =
      (conv?.customer_id ? reports.find((r) => r.customer_id === conv.customer_id) : undefined) ||
      reports.find((r) => (convId && r.conversation_id === convId) || phonesMatch(r.customer_phone, item.phone)) ||
      null;
    return { conv, convId, report };
  };

  const loadThreadPreview = (convId: string) => {
    if (requestedConvs.current.has(convId)) return;
    requestedConvs.current.add(convId);

    if (!convById[convId]) {
      void getWhatsAppConversation(convId)
        .then((c) => {
          if (c?.id) {
            setExtraConvs((prev) => ({ ...prev, [c.id]: c }));
          }
        })
        .catch(() => {});
    }

    setThreadMessages((prev) => ({ ...prev, [convId]: { state: 'loading' } }));
    void getWhatsAppConversationMessages(convId)
      .then((res) => {
        setThreadMessages((prev) => ({
          ...prev,
          [convId]: { state: 'ready', messages: res?.messages ?? [] },
        }));
      })
      .catch(() => {
        setThreadMessages((prev) => ({ ...prev, [convId]: { state: 'error' } }));
      });
  };

  useEffect(() => {
    if (!items?.length) return;
    const pendingConvIds = items
      .filter((p) => p.state === 'pending')
      .map((p) => {
        const direct = p.conversation_id;
        if (direct) return direct;
        return conversations.find((c) => phonesMatch(c.customer_phone, p.phone))?.id || null;
      })
      .filter((cid): cid is string => Boolean(cid));

    for (const cid of Array.from(new Set(pendingConvIds)).slice(0, 12)) {
      loadThreadPreview(cid);
    }
  }, [items, conversations]);

  const decide = async (item: Proposal, send: boolean) => {
    if (locked.current || (send && (!reviewed || reviewed.id !== item.id))) return;
    locked.current = true;
    setBusy({ id: item.id, action: send ? 'approve' : 'reject' });
    setError('');
    setNotice('');
    try {
      const result = await api.whatsappReview<Proposal>('/' + item.id + (send ? '/approve' : '/reject'), {
        method: 'POST',
        body: send ? JSON.stringify({ confirm: true, phone: item.phone, body: item.body }) : undefined,
      });
      setItems(prev => prev?.map(p => p.id === result.id ? result : p));
      setNotice(send ? 'Sent to ' + item.phone + '.' : 'Rejected. No message sent to ' + item.phone + '.');
      onChanged?.();
    } catch (e) {
      setError(failure(e));
    } finally {
      setReviewed(undefined);
      setBusy(null);
      locked.current = false;
      setVersion(v => v + 1);
    }
  };

  const renderContactContext = (item: Proposal, isPending: boolean) => {
    const { conv, convId, report } = resolveContext(item);
    const msgEntry = convId ? threadMessages[convId] : undefined;
    const loadedMsgs = msgEntry?.state === 'ready' ? msgEntry.messages : undefined;
    const compliance = getConversationComplianceState(conv, report, loadedMsgs);
    const contactName = conv?.customer_name || report?.customer_name || '';
    const highlights = !loadedMsgs && report?.conversation_highlights?.length
      ? report.conversation_highlights.slice(-2)
      : [];
    const recentMsgs = loadedMsgs ? loadedMsgs.slice(-3) : [];
    const isExpanded = Boolean(expandedHistory[item.id]);
    const showHistorySection = isPending || isExpanded || Boolean(highlights.length) || Boolean(conv?.last_message_preview);

    return (
      <div className="space-y-2 rounded-xl border border-bronze-faint bg-canvas-soft/85 p-3 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5 min-w-0">
            <span className="font-semibold text-ivory">
              {contactName || (item.batch_id ? 'Batch sheet contact' : 'Workspace contact')}
            </span>
            {compliance.isOptedOut ? (
              <span className="inline-flex items-center gap-1 rounded-full border border-danger-600/45 bg-danger-100 px-2 py-0.5 font-semibold text-danger-700">
                <ShieldAlert size={12} />
                Opted Out (STOP)
              </span>
            ) : compliance.isServerPaused ? (
              <span className="inline-flex rounded-full border border-warning-600/40 bg-warning-100 px-2 py-0.5 font-semibold text-warning-700">
                Thread paused
              </span>
            ) : conv ? (
              <span className="inline-flex rounded-full border border-bronze bg-canvas-overlay px-2 py-0.5 font-medium text-ivory-muted">
                {conv.handler_type === 'human' ? 'Human handling' : conv.handler_type === 'ai' ? 'AI active' : conv.status}
              </span>
            ) : null}
            {report?.interest_level && !compliance.isOptedOut && (
              <span className="inline-flex rounded-full border border-brand-500/35 bg-brand-100 px-2 py-0.5 font-semibold capitalize text-brand-800">
                {report.interest_level?.replace('_', ' ') || 'Unknown'}
              </span>
            )}
          </div>

          {convId && !isPending && (
            <button
              type="button"
              onClick={() => {
                loadThreadPreview(convId);
                setExpandedHistory((prev) => ({ ...prev, [item.id]: !prev[item.id] }));
              }}
              className="inline-flex items-center gap-1 font-semibold text-brand-800 hover:underline"
            >
              {isExpanded ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
              {isExpanded ? 'Hide thread history' : 'View thread history'}
            </button>
          )}
        </div>

        {(report?.detected_intent || conv?.active_deal) && (
          <p className="text-ivory-muted leading-snug">
            {report?.detected_intent && <span className="text-ivory font-medium">{report.detected_intent}</span>}
            {report?.detected_intent && conv?.active_deal && ' · '}
            {conv?.active_deal && (
              <span className="font-medium text-brand-800">
                Deal: {conv.active_deal.title} ({conv.active_deal.status})
              </span>
            )}
          </p>
        )}

        {report?.summary && (
          <p className="text-ivory-muted leading-relaxed">{report.summary}</p>
        )}

        {showHistorySection && (
          <div className="space-y-1.5 border-t border-bronze-faint pt-2">
            {msgEntry?.state === 'loading' ? (
              <p className="inline-flex items-center gap-1.5 text-ivory-muted">
                <Loader2 size={12} className="animate-spin text-brand-700" />
                Loading prior thread messages…
              </p>
            ) : recentMsgs.length > 0 ? (
              <div className="space-y-1.5">
                <span className="block font-semibold text-ivory-muted">
                  Recent conversation history
                </span>
                {recentMsgs.map((m) => (
                  <div key={m.id} className="rounded-lg border border-bronze-faint bg-canvas-overlay px-2.5 py-1.5">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-ivory-muted">
                      <span className="font-semibold text-ivory">
                        {m.direction === 'inbound'
                          ? contactName || item.phone
                          : m.sender_type === 'ai'
                            ? m.agent_name || 'PONDO AI'
                            : 'Operator'}
                      </span>
                      {m.created_at && (
                        <span className="tabular-nums">{formatReviewTime(m.created_at)}</span>
                      )}
                    </div>
                    <p className="mt-0.5 whitespace-pre-wrap break-words text-ivory">{m.body}</p>
                  </div>
                ))}
              </div>
            ) : highlights.length > 0 ? (
              <div className="space-y-1">
                <span className="block font-semibold text-ivory-muted">
                  Recent conversation highlights
                </span>
                {highlights.map((h, idx) => (
                  <p key={idx} className="text-ivory-muted">
                    <strong className="text-ivory">{h.sender}:</strong> {h.text}
                  </p>
                ))}
              </div>
            ) : conv?.last_message_preview ? (
              <p className="text-ivory-muted">
                <strong className="text-ivory">Latest message:</strong> {conv.last_message_preview}
              </p>
            ) : convId ? (
              <p className="text-ivory-muted">
                No prior messages on this WhatsApp thread yet (first-contact draft).
              </p>
            ) : (
              <p className="text-ivory-muted">
                No prior conversation thread linked to this contact yet.
              </p>
            )}
          </div>
        )}
      </div>
    );
  };

  const waiting = items?.filter(p => p.state === 'pending') ?? [];
  const openings = waiting.filter(p => p.batch_id);
  const followUps = waiting.filter(p => !p.batch_id);
  const pending = [...openings, ...followUps];
  const history = items?.filter(p => p.state !== 'pending') ?? [];
  return (
    <section aria-label="Message approvals" className="min-h-0 flex-1 overflow-y-auto bg-canvas p-4 sm:p-6">
      <div className="mx-auto max-w-3xl space-y-4 text-sm text-ivory">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-ivory">Review messages</h2>
            <p className="mt-1 text-sm text-ivory-muted">
              Review opening messages here. AI handles routine replies and pauses when a customer needs your decision. Reminders always need approval.
            </p>
          </div>
          {items && (
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="rounded-full border border-brand-500/40 bg-brand-100 px-3 py-1 font-semibold text-brand-800">
                Needs your reply ({questions.length})
              </span>
              <span className="rounded-full border border-brand-500/40 bg-brand-100 px-3 py-1 font-semibold text-brand-800">
                Openings ({openings.length}) · Follow-ups ({followUps.length})
              </span>
              <span className="rounded-full border border-bronze bg-canvas-overlay px-3 py-1 font-medium text-ivory-muted">
                Decisions ({history.length})
              </span>
            </div>
          )}
        </div>
        {(offline || error) && (
          <p role="alert" className="rounded-xl border border-danger-600/35 bg-danger-100 p-3 text-sm font-medium text-danger-700">
            {offline || error}
          </p>
        )}
        {notice && (
          <p role="status" className="flex items-center gap-2 rounded-xl border border-success-600/35 bg-success-100/70 p-3 text-sm font-medium text-success-700">
            <Check size={16} />{notice}
          </p>
        )}
        {!!questions.length && <h3 className="font-semibold">Conversations waiting for you</h3>}
        {questions.map(question => (
          <article key={question.message_id} className="space-y-2 rounded-xl border border-warning-600/40 bg-canvas-overlay p-4">
            <p className="text-xs font-semibold text-warning-700">AI paused · Your reply needed</p>
            <p className="text-sm font-semibold break-words">{question.name} · {question.phone}</p>
            {question.previous && <p className="text-xs text-ivory-muted whitespace-pre-wrap break-words">Last message sent · {question.previous}</p>}
            <blockquote className="whitespace-pre-wrap break-words text-sm"><strong>Customer</strong> · {question.request}</blockquote>
            <p className="text-sm text-ivory-muted">What would you like to say? Open the chat to answer directly. Resume AI only when ready.</p>
            {onOpenConversation && <button type="button" className="rounded-lg bg-brand-500 px-3 py-2 text-sm font-semibold text-ink"
              onClick={() => onOpenConversation(question.conversation_id)}>Open chat and reply</button>}
          </article>
        ))}
        {!items && !offline && <p className="text-sm text-ivory-muted">Loading reviews…</p>}
        {items && !pending.length && !questions.length && (
          <p className="rounded-2xl border border-bronze bg-canvas-overlay p-5 text-sm text-ivory-muted">
            No messages awaiting review.
          </p>
        )}
        {!!pending.length && <h3 className="font-semibold">Messages to approve before sending</h3>}
        {pending.map(item => {
          const checked = reviewed?.id === item.id && reviewed.phone === item.phone && reviewed.body === item.body;
          const { conv, convId } = resolveContext(item);
          const displayName = conv?.customer_name;
          const isApproving = busy?.id === item.id && busy.action === 'approve';
          const isRejecting = busy?.id === item.id && busy.action === 'reject';

          return (
            <article key={item.id} aria-label={item.phone} className="space-y-3 rounded-2xl border border-bronze bg-canvas-overlay p-4 sm:p-5 shadow-card">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-baseline gap-2">
                  <strong className="text-base font-semibold text-ivory">
                    {displayName ? `${displayName} · ` : ''}
                    <span className="tabular-nums">{item.phone}</span>
                  </strong>
                </div>
                <span className="text-xs text-ivory-muted">
                  {item.is_update ? 'Update reminder' : item.row_number ? 'Opening message · Row ' + item.row_number : item.task_id ? 'Schedule' : 'Follow-up'} · {formatReviewTime(item.created_at)}
                </span>
              </div>
              {renderContactContext(item, true)}
              <div className="space-y-1">
                <span className="block text-xs font-semibold text-ivory-muted">Proposed message</span>
                <p className="whitespace-pre-wrap break-words rounded-xl border border-bronze-faint bg-canvas-soft p-3.5 text-sm leading-relaxed text-ivory" dir="auto">{item.body}</p>
              </div>
              <label className="flex min-h-[44px] items-center gap-2.5 text-sm text-ivory cursor-pointer">
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={!!busy}
                  onChange={e => setReviewed(e.target.checked ? item : undefined)}
                  className="h-4 w-4 rounded border-bronze-light accent-brand-600"
                />
                <span>I reviewed the number and message.</span>
              </label>
              <div className="flex flex-wrap items-center justify-between gap-2">
                {convId && onOpenConversation ? (
                  <button
                    type="button"
                    onClick={() => onOpenConversation(convId)}
                    className={button}
                  >
                    <MessageCircle size={15} />
                    Open conversation
                  </button>
                ) : (
                  <span className="text-xs text-ivory-muted">No conversation thread yet</span>
                )}
                <div className="flex flex-wrap justify-end gap-2">
                  <button
                    type="button"
                    className={button + ' border-danger-600/35 text-danger-700 hover:bg-danger-100/50'}
                    disabled={!!busy || !!offline}
                    onClick={() => void decide(item, false)}
                  >
                    <X size={15} />{isRejecting ? 'Rejecting…' : 'Reject'}
                  </button>
                  <button
                    type="button"
                    className="inline-flex items-center justify-center gap-2 rounded-xl bg-brand-500 px-4 py-2 text-xs font-semibold text-ink hover:bg-brand-hover transition-colors disabled:opacity-50"
                    disabled={!checked || !!busy || !!offline}
                    onClick={() => void decide(item, true)}
                  >
                    <Send size={15} />{isApproving ? 'Sending…' : 'Approve and send'}
                  </button>
                </div>
              </div>
            </article>
          );
        })}
        {history.length > 0 && (
          <div className="space-y-3 pt-2">
            <div>
              <h3 className="text-base font-semibold text-ivory">Recent decisions</h3>
              <p className="text-xs text-ivory-muted mt-0.5">
                Full recipient, decision status, server reason, contact context, exact message body, and thread link.
              </p>
            </div>
            <div className="space-y-3">
              {history.map(item => {
                const { conv, convId } = resolveContext(item);
                const displayName = conv?.customer_name;
                return (
                  <article
                    key={item.id}
                    className="space-y-3 rounded-2xl border border-bronze bg-canvas-overlay p-4 text-sm shadow-sm"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className={`inline-flex rounded-full border px-2.5 py-0.5 text-xs font-semibold capitalize ${stateBadge(item.state)}`}>
                            {item.state}
                          </span>
                          <strong className="text-base font-semibold text-ivory">
                            {displayName ? `${displayName} · ` : ''}
                            <span className="tabular-nums">{item.phone}</span>
                          </strong>
                        </div>
                        <p className="text-xs text-ivory-muted tabular-nums">
                          {item.row_number ? `Sheet row ${item.row_number}` : item.task_id ? 'Schedule' : 'Message review'}
                          {' · Created '}
                          {formatReviewTime(item.created_at)}
                          {item.decided_at ? ` · Updated ${formatReviewTime(item.decided_at)}` : ''}
                        </p>
                      </div>
                      {convId && onOpenConversation ? (
                        <button
                          type="button"
                          onClick={() => onOpenConversation(convId)}
                          className={button + ' shrink-0'}
                        >
                          <MessageCircle size={15} />
                          Open conversation
                        </button>
                      ) : (
                        <span className="text-xs text-ivory-muted shrink-0">No conversation thread yet</span>
                      )}
                    </div>

                    {renderContactContext(item, false)}

                    {item.reason && (
                      <div className="rounded-xl border border-bronze-faint bg-canvas-soft px-3.5 py-2 text-xs text-ivory">
                        <span className="font-semibold">Reason:</span>{' '}
                        <span className="text-ivory-muted">{item.reason}</span>
                      </div>
                    )}

                    <div className="space-y-1">
                      <span className="block text-xs font-semibold text-ivory-muted">
                        Message body
                      </span>
                      <p
                        className="whitespace-pre-wrap break-words rounded-xl border border-bronze-faint bg-canvas-soft p-3.5 text-sm leading-relaxed text-ivory"
                        dir="auto"
                      >
                        {item.body}
                      </p>
                    </div>
                  </article>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
