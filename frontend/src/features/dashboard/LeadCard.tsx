import { useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import {
  Phone,
  Mail,
  ChevronDown,
  Calendar,
  Sparkles,
} from 'lucide-react';
import ScoreGauge from '../../shared/components/ScoreGauge';
import Badge from '../../shared/components/Badge';
import type { Lead } from '../../services/types';

interface LeadCardProps {
  lead: Lead;
  onExecuteAction?: (leadId: string, action: string) => void;
  /** Briefly tints the card when a new lead arrives. */
  isNew?: boolean;
}

export default function LeadCard({
  lead,
  isNew = false,
}: LeadCardProps) {
  const [expanded, setExpanded] = useState(false);

  const isHot = lead.temperature === 'HOT';
  const isWarm = lead.temperature === 'WARM';

  const tempBadgeVariant = isHot ? 'danger' : isWarm ? 'warning' : 'info';
  const tempLabel = isHot ? 'HOT LEAD' : isWarm ? 'WARM' : 'COLD';

  const borderColor = isHot
    ? 'border-l-danger-500'
    : isWarm
    ? 'border-l-warning-500'
    : 'border-l-peach-400';

  const summary = lead.summary;
  const blocked = Boolean(summary?.restrictions.length);
  const leadScore = typeof lead.score === 'number' ? lead.score : null;

  return (
    <div
      className={`bg-canvas-overlay rounded-xl shadow-card border border-bronze border-l-4 ${borderColor} p-5 hover:border-bronze-light transition-colors ${
        isNew ? 'lead-flash' : ''
      }`}
    >
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
        {/* Left: Customer Info & Requirements */}
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-3 flex-wrap">
            <h3 className="text-base font-semibold text-ivory truncate">
              {lead.customer_name}
            </h3>
            <Badge variant={tempBadgeVariant} size="sm">
              {tempLabel}
            </Badge>
            <span className="relative inline-flex overflow-hidden text-xs font-semibold px-2 py-0.5 rounded bg-canvas-raised text-ivory-muted border border-bronze-faint">
              <AnimatePresence initial={false} mode="popLayout">
                <motion.span
                  key={lead.status}
                  initial={{ opacity: 0, y: 4 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -4 }}
                  transition={{ duration: 0.16, ease: 'easeOut' }}
                >
                  {lead.status}
                </motion.span>
              </AnimatePresence>
            </span>
          </div>

          <div className="mt-2 flex items-center gap-4 text-xs text-ivory-muted flex-wrap">
            {lead.phone && (
              <span className="flex items-center gap-1 font-mono">
                <Phone className="w-3.5 h-3.5 text-ivory-muted" />
                {lead.phone}
              </span>
            )}
            {lead.email && (
              <span className="flex min-w-0 items-center gap-1">
                <Mail className="w-3.5 h-3.5 shrink-0 text-ivory-muted" />
                <span className="break-all">{lead.email}</span>
              </span>
            )}
            <span className="flex items-center gap-1">
              <Calendar className="w-3.5 h-3.5 text-ivory-muted" />
              Source: <strong className="text-ivory">{lead.source || 'Unknown'}</strong>
            </span>
          </div>

          <div className="mt-3 space-y-2 text-sm leading-relaxed break-words">
            {blocked && <p className="font-semibold text-danger-700">{summary?.restrictions.join(' · ')}</p>}
            <p className="flex gap-2"><Sparkles aria-hidden className="mt-1 w-4 h-4 shrink-0 text-brand-700" />
              {summary?.next_action || 'Refresh to check contact restrictions.'}</p>
            {!!summary && <div className="flex flex-wrap gap-2 text-xs">
              {Object.entries(summary.confirmed).map(([label,value]) =>
                <span key={label} className="rounded-md border border-brand-200 bg-brand-100 text-brand-800 px-2 py-1">{label} · {value}</span>)}
            </div>}
          </div>
        </div>

        <div className="flex items-center gap-3 self-end sm:self-center shrink-0">
          <span className="text-xs text-ivory-muted">Lead score</span>
          <div className="relative">
            {leadScore !== null ? (
              <ScoreGauge score={leadScore} size={64} />
            ) : (
              <span className="inline-flex h-16 w-16 items-center justify-center rounded-full border border-bronze bg-canvas-raised text-xs font-semibold text-ivory-muted">
                N/A
              </span>
            )}
          </div>

          <button
            onClick={() => setExpanded(!expanded)}
            className="grid h-10 w-10 shrink-0 place-items-center rounded-lg text-ivory-muted hover:text-ivory hover:bg-canvas-raised transition-colors"
            aria-label={`${expanded ? 'Hide' : 'Show'} details for ${lead.customer_name}`}
            aria-expanded={expanded}
          >
            <ChevronDown
              className={`w-5 h-5 transition-transform duration-200 ${
                expanded ? 'rotate-180' : ''
              }`}
            />
          </button>
        </div>
      </div>

      {/* Expanded Intelligence Panel */}
      {expanded && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: 0.16, ease: 'easeOut' }}
            className="mt-4 pt-4 border-t border-bronze-faint space-y-3"
          >
            {summary && <div className="space-y-2 text-sm leading-relaxed break-words">
              <h4 className="font-semibold">Customer statements</h4>
              {Object.keys(summary.confirmed).length === 0 && <p>No recent confirmed preferences.</p>}
              {Object.entries(summary.stated_at).map(([label,stamp]) =>
                <p key={label}>{label} · {stamp ? new Date(stamp).toLocaleString() : 'Date unknown'}</p>)}
              <p className="text-ivory-muted">Only statements from the last {summary.review_days} days appear as current.</p>
              {summary.conflicts.length > 0 && <p className="text-danger-700">Conflicting · {summary.conflicts.join(', ')}</p>}
              {summary.stale.length > 0 && <p>Outdated or undated · {summary.stale.join(', ')}</p>}
              {summary.unknown.length > 0 && <p>Unknown · {summary.unknown.join(', ')}</p>}
            </div>}

            {/* Interaction Notes */}
            {Boolean(lead.notes?.length) && (
              <div className="text-xs text-ivory-muted bg-canvas-raised rounded-lg p-3 border border-bronze-faint">
                <span className="font-semibold text-ivory">Interaction Log &amp; Signals:</span>
                <p className="mt-1 font-mono text-xs leading-relaxed">
                  {typeof lead.notes === 'string'
                    ? lead.notes
                    : Array.isArray(lead.notes)
                    ? (lead.notes as string[]).join(' • ')
                    : 'No notes recorded.'}
                </p>
              </div>
            )}
          </motion.div>
      )}
    </div>
  );
}
