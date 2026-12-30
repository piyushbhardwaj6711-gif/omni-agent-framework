import { useEffect, useState } from 'react';
import {
  Activity,
  ArrowLeft,
  Bot,
  Brain,
  Briefcase,
  CalendarClock,
  CheckCircle2,
  Clock,
  Save,
  ShieldAlert,
  Sparkles,
  User,
  XCircle,
} from 'lucide-react';
import { refreshWhatsAppCustomerReport } from '../../services/connectors';
import { getConversationComplianceState } from './optOutHelpers';
import { formatDealPrice } from '../../domains/real-estate/utils';
import type { Agent } from '../../services/agentTypes';
import type {
  AgentExecutionRecord,
  WhatsAppConversation,
  WhatsAppCustomerDetail,
} from '../../services/connectorTypes';

interface CustomerContextProps {
  conversation: WhatsAppConversation | null;
  customer: WhatsAppCustomerDetail | null;
  executions: AgentExecutionRecord[];
  agents: Agent[];
  /** Returns to the active thread below lg. */
  onBack?: () => void;
  onAssignAgent: (agentId: string | null) => Promise<void>;
  onUpdateCustomer: (updates: {
    name?: string;
    email?: string;
    notes?: string;
  }) => Promise<void>;
}

export default function CustomerContext({
  conversation,
  customer,
  executions,
  agents,
  onBack,
  onAssignAgent,
  onUpdateCustomer,
}: CustomerContextProps) {
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [notes, setNotes] = useState('');
  const [saving, setSaving] = useState(false);
  const [savedFlag, setSavedFlag] = useState(false);
  const [refreshingRep, setRefreshingRep] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  useEffect(() => {
    setName(customer?.name || '');
    setEmail(customer?.email || '');
    setNotes(customer?.notes || '');
    setSavedFlag(false);
    setActionError(null);
  }, [conversation?.id, customer?.id, customer?.name, customer?.email, customer?.notes]);

  if (!conversation) {
    return (
      <aside className="hidden w-full items-center justify-center border-l border-bronze-faint bg-canvas-soft p-6 text-center xl:flex">
        <p className="text-sm text-ivory-muted leading-relaxed">
          Customer details, assigned AI agent, and task execution audit log will
          appear here.
        </p>
      </aside>
    );
  }

  const handleSave = async () => {
    setSaving(true);
    setActionError(null);
    try {
      await onUpdateCustomer({ name, email, notes });
      setSavedFlag(true);
      setTimeout(() => setSavedFlag(false), 2000);
    } catch (error) {
      setActionError(
        error instanceof Error ? error.message : 'Failed to save customer updates.',
      );
    } finally {
      setSaving(false);
    }
  };

  const compliance = getConversationComplianceState(conversation, customer?.report);

  return (
    <aside className="flex h-full w-full flex-col overflow-y-auto border-bronze-faint bg-canvas-soft xl:border-l">
      {onBack && (
        <div className="flex items-center gap-2 border-b border-bronze-faint px-4 py-2 xl:hidden">
          <button
            type="button"
            onClick={onBack}
            className="inline-flex items-center gap-1.5 min-h-[44px] px-2 -ml-2 text-sm font-medium text-ivory-muted hover:text-ivory"
          >
            <ArrowLeft className="w-4 h-4" />
            Back to conversation
          </button>
        </div>
      )}
      {actionError && (
        <p role="alert" className="mx-4 mt-3 rounded-xl border border-danger-500/45 bg-danger-100/80 px-3 py-2 text-xs font-medium text-danger-700">
          {actionError}
        </p>
      )}
      {compliance.isOptedOut && (
        <div
          role="alert"
          className="m-4 mb-0 rounded-xl border border-danger-500/45 bg-danger-100/75 p-3 text-xs text-danger-700 space-y-1"
        >
          <p className="font-semibold flex items-center gap-1.5">
            <ShieldAlert className="w-4 h-4 shrink-0" />
            Opted Out (STOP) · Server Paused
          </p>
          <p className="leading-relaxed">
            Server state: <span className="font-mono">{compliance.rawStateLabel}</span>. Automated replies and scheduled follow-ups are blocked unless the contact opts back in.
          </p>
        </div>
      )}
      {/* Customer Profile */}
      <div className="p-4 border-b border-bronze-faint space-y-3">
        <div className="flex items-center gap-2">
          <User className="w-4 h-4 text-brand-700" />
          <h3 className="text-xs font-bold uppercase tracking-wider text-ivory">
            Customer Profile
          </h3>
        </div>

        <div className="space-y-3">
          <div>
            <label htmlFor="customer-name" className="block text-xs font-semibold text-ivory-muted mb-1">
              Name
            </label>
            <input
              id="customer-name"
              type="text"
              name="pondo_customer_name"
              autoComplete="off"
              data-lpignore="true"
              data-1p-ignore="true"
              data-form-type="other"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="w-full rounded-lg border border-bronze bg-canvas-overlay px-3 py-2 text-base sm:text-sm text-ivory outline-none focus:border-brand-600"
            />
          </div>

          <div>
            <label className="block text-xs font-semibold text-ivory-muted mb-1">
              WhatsApp Number
            </label>
            <p className="text-sm font-mono text-ivory tabular-nums break-all">
              +{conversation.customer_phone.replace(/^\+/, '')}
            </p>
          </div>

          <div>
            <label htmlFor="customer-email" className="block text-xs font-semibold text-ivory-muted mb-1">
              Email
            </label>
            <input
              id="customer-email"
              type="email"
              name="pondo_customer_email"
              autoComplete="off"
              data-lpignore="true"
              data-1p-ignore="true"
              data-form-type="other"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="customer@example.com"
              className="w-full rounded-lg border border-bronze bg-canvas-overlay px-3 py-2 text-base sm:text-sm text-ivory placeholder:text-ivory-muted outline-none focus:border-brand-600"
            />
          </div>

          <div>
            <label htmlFor="customer-notes" className="block text-xs font-semibold text-ivory-muted mb-1">
              Internal Notes
            </label>
            <textarea
              id="customer-notes"
              rows={3}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Budget, preferences, follow-up notes..."
              className="w-full rounded-lg border border-bronze bg-canvas-overlay px-3 py-2 text-base sm:text-sm text-ivory placeholder:text-ivory-muted outline-none focus:border-brand-600"
            />
          </div>

          <button
            type="button"
            disabled={saving}
            onClick={() => void handleSave()}
            className="w-full inline-flex items-center justify-center gap-1.5 rounded-xl border border-bronze-light bg-canvas-raised py-2 text-xs font-semibold text-ivory hover:bg-brand-100/70 hover:border-brand-500/60 disabled:opacity-40 transition-colors"
          >
            <Save className="w-3.5 h-3.5" />
            {savedFlag ? 'Saved!' : saving ? 'Saving…' : 'Save Customer Details'}
          </button>
        </div>

        {customer && (
          <div className="pt-1 grid grid-cols-2 gap-2 text-xs text-ivory-muted">
            <div>
              Conversations:{' '}
              <span className="text-ivory font-semibold tabular-nums">
                {customer.conversation_count ?? 1}
              </span>
            </div>
            <div>
              Messages:{' '}
              <span className="text-ivory font-semibold tabular-nums">
                {customer.total_messages ?? conversation.message_count}
              </span>
            </div>
          </div>
        )}
      </div>

      {/* AI Customer Report & Communication Adaptation */}
      {customer?.report && (
        <div className="p-4 border-b border-bronze-faint space-y-3 bg-canvas-overlay/45">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 min-w-0">
              <Brain className="w-4 h-4 text-brand-700 shrink-0" />
              <h3 className="text-xs font-bold uppercase tracking-wider text-ivory">
                AI Customer Report
              </h3>
            </div>
            <button
              type="button"
              disabled={refreshingRep}
              onClick={async () => {
                if (!customer) return;
                setRefreshingRep(true);
                setActionError(null);
                try {
                  await refreshWhatsAppCustomerReport(customer.id);
                  await onUpdateCustomer({});
                } catch (error) {
                  setActionError(
                    error instanceof Error ? error.message : 'Failed to refresh customer report.',
                  );
                } finally {
                  setRefreshingRep(false);
                }
              }}
              className="inline-flex items-center gap-1 rounded-lg border border-bronze bg-canvas-soft px-2.5 py-1 text-xs font-medium text-ivory hover:border-brand-500 disabled:opacity-50"
            >
              <Sparkles className={`w-3.5 h-3.5 text-brand-700 ${refreshingRep ? 'animate-pulse' : ''}`} />
              {refreshingRep ? 'Updating…' : 'Refresh'}
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="rounded-full border border-brand-500/40 bg-brand-100 px-2.5 py-0.5 font-semibold text-brand-800 capitalize">
              {customer.report.interest_level?.replace('_', ' ') || 'Unknown'}
            </span>
            <span className="rounded-full border border-bronze bg-canvas-soft px-2.5 py-0.5 font-medium text-ivory capitalize">
              {customer.report.sentiment}
            </span>
            <span className="max-w-full break-words rounded-full border border-bronze bg-canvas-soft px-2.5 py-0.5 text-ivory-muted">
              {customer.report.communication_profile?.language || 'Language unknown'}
            </span>
          </div>

          <p className="text-xs leading-relaxed text-ivory">
            {customer.report.summary}
          </p>

          <p className="text-xs text-ivory-muted">
            <strong className="text-ivory">Intent:</strong> {customer.report.detected_intent}
          </p>
          <div className="space-y-2 pt-1">
            {customer.report.owner_suggestion && (
              <div className="rounded-xl border border-bronze bg-canvas-soft p-2.5 text-xs">
                <span className="font-semibold text-ivory block mb-0.5">What You Should Do:</span>
                <span className="text-ivory-muted leading-relaxed">
                  {customer.report.owner_suggestion}
                </span>
              </div>
            )}
            {compliance.isOptedOut ? (
              <div className="rounded-xl border border-danger-500/40 bg-danger-100/65 p-2.5 text-xs text-danger-700">
                <span className="font-semibold block mb-0.5">Compliance Hold (Opt-Out):</span>
                <span className="leading-relaxed block">
                  {customer.report.pondo_suggestion || customer.report.next_recommended_action}
                </span>
              </div>
            ) : (
              <div className="rounded-xl border border-brand-500/35 bg-brand-100/55 p-2.5 text-xs">
                <span className="font-semibold text-brand-800 block mb-0.5">What PONDO Should Do:</span>
                <span className="text-ivory leading-relaxed">
                  {customer.report.pondo_suggestion || customer.report.next_recommended_action}
                </span>
              </div>
            )}
          </div>

          {customer.schedules && customer.schedules.filter((s) => s.status === 'scheduled').length > 0 && (
            <div className="pt-2 border-t border-bronze-faint space-y-1">
              <p className="text-xs font-semibold text-ivory flex items-center gap-1.5">
                <CalendarClock className="w-3.5 h-3.5 text-brand-700" />
                Upcoming Schedules
              </p>
              {customer.schedules
                .filter((s) => s.status === 'scheduled')
                .slice(0, 3)
                .map((s) => (
                  <p key={s.id} className="text-xs text-ivory-muted truncate">
                    • {s.title} ({s.schedule_mode})
                  </p>
                ))}
            </div>
          )}
        </div>
      )}

      {/* Active Deal Guardrails */}
      {conversation.active_deal && (
        <div className="p-4 border-b border-bronze-faint space-y-2.5">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 min-w-0">
              <Briefcase className="w-4 h-4 text-brand-700 shrink-0" />
              <h3 className="text-xs font-bold uppercase tracking-wider text-ivory">
                Active Deal
              </h3>
            </div>
            <span className="rounded-full border border-brand-500/40 bg-brand-100 px-2.5 py-0.5 text-xs font-semibold text-brand-800 capitalize">
              {conversation.active_deal.status}
            </span>
          </div>
          <p className="text-sm font-semibold text-ivory truncate">
            {conversation.active_deal.title}
          </p>
          <div className="grid grid-cols-2 gap-2 text-xs text-ivory-muted tabular-nums">
            <div>
              Asking:{' '}
              <span className="text-ivory font-semibold block sm:inline">
                {conversation.active_deal.asking_price != null
                  ? formatDealPrice(conversation.active_deal.asking_price, conversation.active_deal.currency)
                  : '—'}
              </span>
            </div>
            <div>
              Target:{' '}
              <span className="text-ivory font-semibold block sm:inline">
                {conversation.active_deal.target_price != null
                  ? formatDealPrice(conversation.active_deal.target_price, conversation.active_deal.currency)
                  : '—'}
              </span>
            </div>
            <div>
              Floor (secret):{' '}
              <span className="text-warning-700 font-semibold block sm:inline">
                {conversation.active_deal.floor_price != null
                  ? formatDealPrice(conversation.active_deal.floor_price, conversation.active_deal.currency)
                  : '—'}
              </span>
            </div>
            <div>
              Buyer offer:{' '}
              <span className="text-brand-800 font-semibold block sm:inline">
                {conversation.active_deal.current_offer != null
                  ? formatDealPrice(conversation.active_deal.current_offer, conversation.active_deal.currency)
                  : '—'}
              </span>
            </div>
          </div>
          {conversation.active_deal.last_note && (
            <p className="text-xs text-ivory-muted leading-relaxed">
              {conversation.active_deal.last_note}
            </p>
          )}
        </div>
      )}

      {/* Assigned Agent */}
      <div className="p-4 border-b border-bronze-faint space-y-2.5">
        <div className="flex items-center gap-2">
          <Bot className="w-4 h-4 text-brand-700" />
          <h3 className="text-xs font-bold uppercase tracking-wider text-ivory">
            Assigned AI Agent
          </h3>
        </div>

        <select
          aria-label="Assigned agent"
          value={conversation.agent_id || ''}
          onChange={(e) => {
            setActionError(null);
            void onAssignAgent(e.target.value ? e.target.value : null).catch((error) => {
              setActionError(
                error instanceof Error ? error.message : 'Failed to reassign agent.',
              );
            });
          }}
          className="w-full rounded-lg border border-bronze bg-canvas-overlay px-3 py-2 text-base sm:text-sm text-ivory outline-none focus:border-brand-600"
        >
          <option value="">Default PONDO Sales Agent</option>
          {agents.map((ag) => (
            <option key={ag.id} value={ag.id}>
              {ag.name} ({ag.status})
            </option>
          ))}
        </select>

        <p className="text-xs leading-relaxed text-ivory-muted">
          {compliance.isOptedOut
            ? 'Opted-out threads remain paused on the server — the assigned agent will not send automated replies.'
            : 'Only active agents execute tools. Switching agents routes future messages on this thread to the selected agent.'}
        </p>
      </div>

      {/* Task Execution History */}
      <div className="p-4 space-y-3 flex-1">
        <div className="flex items-center gap-2">
          <Activity className="w-4 h-4 text-brand-700" />
          <h3 className="text-xs font-bold uppercase tracking-wider text-ivory">
            Task Execution History
          </h3>
        </div>

        {executions.length === 0 ? (
          <p className="text-xs text-ivory-muted">
            No autonomous agent actions recorded on this thread yet.
          </p>
        ) : (
          <div className="space-y-2">
            {executions.map((ex) => (
              <div
                key={ex.id}
                className="rounded-xl border border-bronze bg-canvas-overlay p-3 space-y-1.5"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-ivory">
                    {ex.success ? (
                      <CheckCircle2 className="w-3.5 h-3.5 text-success-700 shrink-0" />
                    ) : (
                      <XCircle className="w-3.5 h-3.5 text-danger-700 shrink-0" />
                    )}
                    {ex.tool_name || ex.intent}
                  </span>
                  {ex.duration_ms != null && (
                    <span className="inline-flex items-center gap-1 text-xs text-ivory-muted tabular-nums">
                      <Clock className="w-3 h-3" />
                      {ex.duration_ms}ms
                    </span>
                  )}
                </div>

                <p className="text-xs text-ivory-muted">
                  Intent: <code className="break-all font-medium text-peach-800">{ex.intent}</code>
                </p>

                {ex.error_message && (
                  <p className="text-xs text-danger-700 font-medium">
                    {ex.error_message}
                  </p>
                )}

                {ex.created_at && (
                  <p className="text-xs text-ivory-muted tabular-nums">
                    {new Date(ex.created_at).toLocaleString()}
                  </p>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </aside>
  );
}
