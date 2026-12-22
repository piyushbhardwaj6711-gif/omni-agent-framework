import { useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import {
  Phone,
  Mail,
  MapPin,
  Home,
  CreditCard,
  ChevronDown,
  Calendar,
  Sparkles,
} from 'lucide-react';
import ScoreGauge from '../../shared/components/ScoreGauge';
import Badge from '../../shared/components/Badge';
import { formatLakhs } from '../../domains/real-estate/utils';
import type { Lead } from '../../services/types';

interface LeadCardProps {
  lead: Lead;
  onExecuteAction?: (leadId: string, action: string) => void;
  /** Briefly tints the card when a new lead arrives. */
  isNew?: boolean;
}

export default function LeadCard({
  lead,
  onExecuteAction,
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

  const locations =
    Array.isArray(lead.preferred_locations) && lead.preferred_locations.length > 0
      ? lead.preferred_locations.join(', ')
      : 'Location not set';

  const budgetText = lead.budget_max ? formatLakhs(lead.budget_max) : 'Not stated';
  const convLabel =
    typeof lead.conversion_probability === 'number'
      ? `${Math.round(lead.conversion_probability * 100)}%`
      : '—';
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
              Source: <strong className="text-ivory">WhatsApp / Chat</strong>
            </span>
          </div>

          {/* Quick Requirements Bar */}
          <div className="mt-3 flex items-center gap-2 flex-wrap text-xs font-medium">
            <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-brand-100 text-brand-800 border border-brand-200">
              <Home className="w-3.5 h-3.5" />
              {lead.bhk_preference ? `${lead.bhk_preference} BHK` : 'Unit TBD'}
            </span>
            <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-success-100 text-success-700 border border-success-200">
              <MapPin className="w-3.5 h-3.5" />
              {locations}
            </span>
            <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-warning-100 text-warning-700 border border-warning-200">
              Budget: {budgetText}
            </span>
            {lead.financing_needed && (
              <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-peach-100 text-brand-800 border border-peach-200">
                <CreditCard className="w-3.5 h-3.5" />
                Loan Required
              </span>
            )}
          </div>
        </div>

        {/* Right: Score Gauge & Conversion Prob */}
        <div className="flex items-center gap-2 sm:gap-4 shrink-0 self-end sm:self-center border-t sm:border-t-0 border-bronze-faint pt-3 sm:pt-0 w-full sm:w-auto justify-between sm:justify-end">
          <div className="min-w-0 text-right">
            <div className="text-xs text-ivory-muted uppercase tracking-wider font-semibold">
              Conv. Probability
            </div>
            <div className="text-xl font-bold text-ivory tabular-nums">
              {convLabel}
            </div>
            <div className="text-xs text-ivory-muted">Lead score</div>
          </div>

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
            className="grid shrink-0 place-items-center rounded-lg text-ivory-muted hover:text-ivory hover:bg-canvas-raised transition-colors"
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
            {/* Next Best Action Suggestion */}
            <div className="p-3 rounded-lg bg-brand-100/60 border border-brand-500/30 flex flex-wrap items-start justify-between gap-3">
              <div className="flex min-w-0 flex-1 items-start gap-2">
                <Sparkles className="w-4 h-4 text-brand-700 shrink-0 mt-0.5" />
                <div className="min-w-0">
                  <div className="text-xs font-bold text-brand-800">
                    Recommended Next-Best-Action:
                  </div>
                  <div className="text-xs text-ivory-muted mt-0.5">
                    {isHot
                      ? 'Call within 10 minutes and confirm the Saturday site visit with property brochure.'
                      : 'Share personalized WhatsApp walkthrough and discuss financing options.'}
                  </div>
                </div>
              </div>

              {onExecuteAction && (
                <button
                  onClick={() =>
                    onExecuteAction(
                      lead.id,
                      isHot ? 'Confirm Site Visit' : 'Send WhatsApp Brochure'
                    )
                  }
                  className="shrink-0 px-3 py-1.5 rounded-md bg-brand-500 hover:bg-brand-hover text-ink text-xs font-semibold transition-colors"
                >
                  Execute Action
                </button>
              )}
            </div>

            {/* Interaction Notes */}
            {lead.notes && (
              <div className="text-xs text-ivory-muted bg-canvas-raised rounded-lg p-3 border border-bronze-faint">
                <span className="font-semibold text-ivory">Interaction Log &amp; Signals:</span>
                <p className="mt-1 font-mono text-xs leading-relaxed">
                  {typeof lead.notes === 'string'
                    ? lead.notes
                    : Array.isArray(lead.notes)
                    ? (lead.notes as string[]).join(' • ')
                    : 'Customer inquired via WhatsApp about 3BHK in Baner with financing options.'}
                </p>
              </div>
            )}
          </motion.div>
      )}
    </div>
  );
}
