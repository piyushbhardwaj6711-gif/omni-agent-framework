import { useMemo, useState } from 'react';
import { motion } from 'framer-motion';
import {
  Bot,
  Brain,
  Briefcase,
  Clock,
  MessageSquare,
  RefreshCw,
  Search,
  Sparkles,
  User,
  UserCheck,
} from 'lucide-react';
import type { CustomerIntelligenceReport } from '../../services/connectorTypes';

interface CustomerReportsPanelProps {
  reports: CustomerIntelligenceReport[];
  loading?: boolean;
  onRefreshAll?: () => Promise<void> | void;
  onRefreshOne: (customerId: string) => Promise<void>;
  onOpenConversation?: (conversationId: string) => void;
  onScheduleCustomer?: (report: CustomerIntelligenceReport) => void;
}

const INTEREST_BADGES: Record<string, string> = {
  hot: 'border-success-500/40 bg-success-100/60 text-success-600',
  closed_won: 'border-success-600/40 bg-success-100 text-success-700',
  warm: 'border-brand-500/40 bg-brand-100/70 text-brand-700',
  cold: 'border-bronze bg-canvas-soft text-ivory-muted',
  paused: 'border-warning-500/40 bg-warning-100/70 text-warning-700',
};

const SENTIMENT_BADGES: Record<string, string> = {
  positive: 'text-success-700',
  neutral: 'text-ivory-muted',
  hesitant: 'text-warning-700',
  frustrated: 'text-danger-400',
};

export default function CustomerReportsPanel({
  reports,
  loading = false,
  onRefreshAll,
  onRefreshOne,
  onOpenConversation,
  onScheduleCustomer,
}: CustomerReportsPanelProps) {
  const [query, setQuery] = useState('');
  const [interestFilter, setInterestFilter] = useState<string>('all');
  const [refreshingId, setRefreshingId] = useState<string | null>(null);

  const filtered = useMemo(() => {
    return reports.filter((r) => {
      if (interestFilter !== 'all' && r.interest_level !== interestFilter) {
        return false;
      }
      if (!query.trim()) return true;
      const q = query.toLowerCase();
      return (
        r.customer_name.toLowerCase().includes(q) ||
        r.customer_phone.toLowerCase().includes(q) ||
        r.summary.toLowerCase().includes(q) ||
        r.detected_intent.toLowerCase().includes(q)
      );
    });
  }, [reports, interestFilter, query]);

  const counts = useMemo(
    () => ({
      total: reports.length,
      hot: reports.filter((r) => r.interest_level === 'hot' || r.interest_level === 'closed_won').length,
      warm: reports.filter((r) => r.interest_level === 'warm').length,
      paused: reports.filter((r) => r.interest_level === 'paused' || r.sentiment === 'frustrated').length,
    }),
    [reports],
  );

  const handleRefreshOne = async (customerId: string) => {
    setRefreshingId(customerId);
    try {
      await onRefreshOne(customerId);
    } finally {
      setRefreshingId(null);
    }
  };

  return (
    <div className="flex-1 min-h-0 flex flex-col bg-canvas/30 overflow-y-auto p-4 sm:p-6 space-y-4">
      {/* Header + Stats */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <Brain className="w-4 h-4 text-brand-500" />
            <h2 className="text-base font-bold text-ivory">
              Customer Intelligence Reports
            </h2>
          </div>
          <p className="text-xs text-ivory-muted mt-0.5">
            Overall WhatsApp chat digest per number (PONDO AI &amp; customer responses) with tailored recommendations for both you and PONDO.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex flex-wrap items-center gap-1.5 rounded-xl border border-bronze bg-canvas-soft px-3 py-1.5 text-[11px]">
            <span className="text-ivory-muted">Total:</span>
            <strong className="text-ivory">{counts.total}</strong>
            <span className="text-ivory-faint">·</span>
            <span className="text-success-700 font-semibold">Hot: {counts.hot}</span>
            <span className="text-ivory-faint">·</span>
            <span className="text-brand-800 font-semibold">Warm: {counts.warm}</span>
            {counts.paused > 0 && (
              <>
                <span className="text-ivory-faint">·</span>
                <span className="text-warning-700 font-semibold">Paused: {counts.paused}</span>
              </>
            )}
          </div>
          {onRefreshAll && (
            <motion.button
              whileHover={{ scale: 1.02 }}
              whileTap={{ scale: 0.97 }}
              type="button"
              onClick={() => void onRefreshAll()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-bronze bg-canvas-overlay px-3 py-1.5 text-xs font-medium text-ivory hover:border-brand-500/60 transition-colors"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
              Refresh
            </motion.button>
          )}
        </div>
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-[200px] max-w-sm">
          <Search className="w-3.5 h-3.5 text-ivory-faint absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="search"
            name="pondo_reports_search"
            aria-label="Search customer reports"
            inputMode="search"
            autoComplete="off"
            autoCorrect="off"
            autoCapitalize="none"
            spellCheck={false}
            data-lpignore="true"
            data-1p-ignore="true"
            data-bwignore="true"
            data-form-type="other"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search number, customer, intent..."
            className="w-full rounded-xl border border-bronze bg-canvas-overlay pl-8 pr-3 py-1.5 text-base sm:text-xs text-ivory placeholder:text-ivory-faint outline-none focus:border-brand-500"
          />
        </div>

        <div role="group" aria-label="Filter by interest" className="inline-flex max-w-full flex-wrap rounded-xl border border-bronze bg-canvas-overlay p-0.5 text-[11px]">
          {['all', 'hot', 'warm', 'cold', 'paused'].map((lvl) => (
            <button
              key={lvl}
              type="button"
              aria-pressed={interestFilter === lvl}
              onClick={() => setInterestFilter(lvl)}
              className={`rounded-lg px-2.5 py-1 capitalize font-medium transition-colors ${
                interestFilter === lvl
                  ? 'bg-brand-500 text-ivory'
                  : 'text-ivory-muted hover:text-ivory'
              }`}
            >
              {lvl}
            </button>
          ))}
        </div>
      </div>

      {/* Report Cards */}
      {filtered.length === 0 ? (
        <motion.div
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.2 }}
          className="rounded-2xl border border-bronze-faint bg-canvas-overlay p-8 text-center"
        >
          <UserCheck className="w-8 h-8 text-brand-500/70 mx-auto mb-2" />
          <p className="text-sm font-semibold text-ivory">No Customer Reports Yet</p>
          <p className="text-xs text-ivory-muted mt-1 max-w-md mx-auto">
            As soon as PONDO AI chats with a customer number on WhatsApp, the full two-way chat summary and suggested actions appear here automatically.
          </p>
        </motion.div>
      ) : (
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
          {filtered.map((rep, idx) => {
            const isRefreshing = refreshingId === rep.customer_id;
            const interestClass =
              INTEREST_BADGES[rep.interest_level] || INTEREST_BADGES.cold;
            const sentClass =
              SENTIMENT_BADGES[rep.sentiment] || SENTIMENT_BADGES.neutral;
            const highlights = rep.conversation_highlights || [];
            const ownerAdvice =
              rep.owner_suggestion ||
              'Review this customer thread and share any flexible terms or personal check-in if needed.';
            const pondoAdvice = rep.pondo_suggestion || rep.next_recommended_action;

            return (
              <motion.div
                key={rep.customer_id}
                initial={{ opacity: 0, y: 10, scale: 0.985 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                transition={{
                  duration: 0.22,
                  delay: Math.min(idx, 6) * 0.035,
                  ease: [0.22, 1, 0.36, 1],
                }}
                whileHover={{ y: -2 }}
                className="rounded-2xl border border-bronze bg-canvas-overlay p-4 space-y-3 shadow-sm hover:border-brand-400/70 transition-colors"
              >
                {/* Header */}
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <h3 className="text-sm font-bold text-ivory truncate">
                        {rep.customer_name}
                      </h3>
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase ${interestClass}`}
                      >
                        {rep.interest_level.replace('_', ' ')}
                      </span>
                      <span className={`text-[11px] font-semibold capitalize ${sentClass}`}>
                        · {rep.sentiment}
                      </span>
                    </div>
                    <p className="text-[11px] font-mono text-ivory-faint mt-0.5">
                      +{rep.customer_phone.replace(/^\+/, '')} · {rep.total_messages} total msgs ({rep.outbound_messages ?? Math.max(0, rep.total_messages - rep.inbound_messages)} AI / {rep.inbound_messages} Client)
                    </p>
                  </div>

                  <motion.button
                    whileHover={{ scale: 1.03 }}
                    whileTap={{ scale: 0.96 }}
                    type="button"
                    disabled={isRefreshing}
                    onClick={() => void handleRefreshOne(rep.customer_id)}
                    title="Deep refresh report with Gemini AI"
                    className="inline-flex items-center gap-1 rounded-lg border border-bronze bg-canvas-soft px-2.5 py-1 text-[11px] font-medium text-ivory hover:border-brand-500 disabled:opacity-50 transition-colors shrink-0"
                  >
                    <Sparkles className={`w-3 h-3 text-brand-500 ${isRefreshing ? 'animate-pulse' : ''}`} />
                    {isRefreshing ? 'Analyzing…' : 'AI Refresh'}
                  </motion.button>
                </div>

                {/* Overall Chat Summary */}
                <p className="text-xs leading-relaxed text-ivory">{rep.summary}</p>

                {/* Two-Way Overall Chat Snapshot (PONDO AI + Customer Response) */}
                {highlights.length > 0 && (
                  <div className="rounded-xl border border-bronze-faint bg-canvas-soft/45 p-2.5 space-y-1.5">
                    <p className="text-[10px] font-semibold uppercase tracking-wider text-ivory-muted">
                      Recent Exchange Snapshot
                    </p>
                    <div className="space-y-1.5 max-h-32 overflow-y-auto pr-1">
                      {highlights.slice(-4).map((h, hIdx) => {
                        const isAI = h.direction === 'outbound';
                        return (
                          <div
                            key={hIdx}
                            className={`text-[11px] rounded-lg px-2.5 py-1.5 leading-snug ${
                              isAI
                                ? 'bg-brand-100/45 border border-brand-500/20 text-ivory'
                                : 'bg-canvas-overlay border border-bronze-faint text-ivory'
                            }`}
                          >
                            <span className="font-semibold text-[10px] text-brand-700 mr-1.5">
                              {h.sender}:
                            </span>
                            <span>{h.text}</span>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}

                {/* Communication Profile & Detected Intent */}
                <div className="rounded-xl border border-bronze-faint bg-canvas-soft/60 p-2.5 space-y-1 text-[11px]">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-semibold text-ivory">Intent:</span>
                    <span className="text-brand-600 font-medium">{rep.detected_intent}</span>
                    <span className="text-ivory-faint">·</span>
                    <span className="font-semibold text-ivory">Style:</span>
                    <span className="text-ivory-muted">
                      {rep.communication_profile.language} ({rep.communication_profile.tone.replace('_', ' ')},{' '}
                      {rep.communication_profile.verbosity})
                    </span>
                  </div>
                  <p className="text-[11px] text-ivory-muted">
                    <strong className="text-ivory">Adaptation:</strong>{' '}
                    {rep.communication_profile.adaptation_guidance}
                  </p>
                </div>

                {/* Dual Action Suggestions: What YOU Should Do vs What PONDO Should Do Now */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  <div className="rounded-xl border border-bronze-faint bg-canvas-soft/75 p-2.5 space-y-1">
                    <p className="inline-flex items-center gap-1 text-[10px] font-bold uppercase tracking-wider text-ivory">
                      <User className="w-3 h-3 text-brand-600" />
                      What You Should Do
                    </p>
                    <p className="text-[11px] leading-snug text-ivory-muted">
                      {ownerAdvice}
                    </p>
                  </div>
                  <div className="rounded-xl border border-brand-500/30 bg-brand-100/35 p-2.5 space-y-1">
                    <p className="inline-flex items-center gap-1 text-[10px] font-bold uppercase tracking-wider text-brand-700">
                      <Bot className="w-3 h-3 text-brand-600" />
                      What PONDO Should Do
                    </p>
                    <p className="text-[11px] leading-snug text-ivory">
                      {pondoAdvice}
                    </p>
                  </div>
                </div>

                {/* Key Facts */}
                {rep.key_facts && rep.key_facts.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {rep.key_facts.slice(0, 4).map((fact, idxF) => (
                      <span
                        key={idxF}
                        className="rounded-lg border border-bronze-faint bg-canvas-soft px-2 py-0.5 text-[10px] text-ivory-muted"
                      >
                        {fact}
                      </span>
                    ))}
                  </div>
                )}

                {/* Footer & Quick Actions */}
                <div className="pt-1.5 border-t border-bronze-faint flex flex-wrap items-center justify-between gap-2 text-[11px]">
                  <div className="min-w-0 flex-1">
                    {rep.active_deal && (
                      <p className="inline-flex items-center gap-1 text-[10px] text-brand-600 font-medium">
                        <Briefcase className="w-3 h-3" />
                        Deal: {rep.active_deal.title} ({rep.active_deal.status})
                      </p>
                    )}
                  </div>

                  <div className="flex items-center gap-1.5 shrink-0">
                    {rep.pending_schedules_count > 0 && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-brand-100/80 px-2 py-0.5 text-[10px] font-semibold text-brand-700">
                        <Clock className="w-2.5 h-2.5" />
                        {rep.pending_schedules_count} scheduled
                      </span>
                    )}
                    {onScheduleCustomer && (
                      <button
                        type="button"
                        onClick={() => onScheduleCustomer(rep)}
                        className="inline-flex items-center gap-1 rounded-lg border border-bronze bg-canvas-soft px-2.5 py-1 text-[11px] font-medium text-ivory hover:border-brand-500 transition-colors"
                      >
                        <Clock className="w-3 h-3 text-brand-500" />
                        Schedule
                      </button>
                    )}
                    {onOpenConversation && rep.conversation_id && (
                      <motion.button
                        whileHover={{ scale: 1.03 }}
                        whileTap={{ scale: 0.96 }}
                        type="button"
                        onClick={() => onOpenConversation(rep.conversation_id!)}
                        className="inline-flex items-center gap-1 rounded-lg bg-brand-500 px-2.5 py-1 text-[11px] font-semibold text-ivory hover:bg-brand-600 transition-colors"
                      >
                        <MessageSquare className="w-3 h-3" />
                        Open Chat
                      </motion.button>
                    )}
                  </div>
                </div>
              </motion.div>
            );
          })}
        </div>
      )}
    </div>
  );
}
