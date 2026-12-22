import { useCallback, useEffect, useState } from 'react';
import ViewSkeleton from '../../shared/components/ViewSkeleton';
import { motion, AnimatePresence } from 'framer-motion';
import {
  ArrowRight,
  Ban,
  Bot,
  CalendarClock,
  CheckCircle2,
  FileBarChart2,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Repeat,
  Sparkles,
  Trash2,
  UserCheck,
  Zap,
} from 'lucide-react';
import type { View } from '../../shared/components/Sidebar';
import {
  getWhatsAppStatus,
  cancelWhatsAppSchedule,
  createWhatsAppSchedule,
  listWhatsAppCustomerReports,
  listWhatsAppSchedules,
  pauseWhatsAppSchedule,
  resumeWhatsAppSchedule,
  runNowWhatsAppSchedule,
} from '../../services/connectors';
import type {
  CustomerIntelligenceReport,
  WhatsAppScheduledTask,
} from '../../services/connectorTypes';
import { isReportOptedOut } from '../whatsapp/optOutHelpers';

interface AutomationsViewProps {
  onNavigate?: (view: View) => void;
  onOpenCustomerReports?: () => void;
  prefillCustomer?: CustomerIntelligenceReport | null;
  onConsumePrefill?: () => void;
}

function safeAsUtc(raw: string): Date {
  const hasZone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(raw);
  return new Date(hasZone ? raw : `${raw}Z`);
}

function describeScheduleRecurrence(raw: string): string {
  const s = raw.trim().toLowerCase();
  if (!s) return 'One-time run at specified time';
  if (s.includes('daily') || s.includes('every day')) {
    return 'Recurring daily in Asia/Kolkata (IST)';
  }
  if (s.includes('every ') || s.includes('weekly') || s.includes('weekday')) {
    return 'Recurring interval in Asia/Kolkata (IST)';
  }
  return 'One-time scheduled run in Asia/Kolkata (IST)';
}

const TIME_PRESETS = [
  'Tomorrow at 11:00 AM',
  'At 11:00 AM daily',
  'Every 2 hours',
  'In 30 minutes',
];

const STATUS_BADGE: Record<string, string> = {
  awaiting_review: 'border-warning-500/40 bg-warning-100/80 text-warning-700',
  scheduled: 'border-brand-500/40 bg-brand-100/80 text-brand-800',
  completed: 'border-success-500/40 bg-success-100/80 text-success-700',
  paused: 'border-warning-500/40 bg-warning-100/80 text-warning-700',
  cancelled: 'border-bronze bg-canvas-soft text-ivory-muted',
  failed: 'border-danger-500/40 bg-danger-100/80 text-danger-700',
};

export default function AutomationsView({
  onNavigate,
  onOpenCustomerReports,
  prefillCustomer,
  onConsumePrefill,
}: AutomationsViewProps) {
  const [schedules, setSchedules] = useState<WhatsAppScheduledTask[]>([]);
  const [reports, setReports] = useState<CustomerIntelligenceReport[]>([]);
  const [loadState, setLoadState] = useState<'initial' | 'refreshing' | 'ready'>('initial');
  const [unavailable, setUnavailable] = useState({ schedules: false, reports: false });
  const loading = loadState !== 'ready';
  const [personal, setPersonal] = useState<boolean>();
  useEffect(() => {
    void getWhatsAppStatus().then(status => setPersonal(status.transport === 'wa_web_bridge')).catch(() => {});
  }, []);
  const [showCreator, setShowCreator] = useState(false);
  const [selectedContext, setSelectedContext] = useState<CustomerIntelligenceReport | null>(null);

  // Schedule form state
  const [phone, setPhone] = useState('');
  const [name, setName] = useState('');
  const [title, setTitle] = useState('');
  const [instructions, setInstructions] = useState('');
  const [taskType, setTaskType] = useState<'FOLLOW_UP' | 'CUSTOM_TASK' | 'NEGOTIATE_DEAL'>('FOLLOW_UP');
  const [scheduleText, setScheduleText] = useState('At 11:00 AM daily');
  const [askingPrice, setAskingPrice] = useState('12000000');
  const [targetPrice, setTargetPrice] = useState('11200000');
  const [floorPrice, setFloorPrice] = useState('10500000');
  const [creating, setCreating] = useState(false);
  const [busyTaskId, setBusyTaskId] = useState<string | null>(null);
  const [banner, setBanner] = useState<string | null>(null);

  const applyReportContext = useCallback((rep: CustomerIntelligenceReport) => {
    setSelectedContext(rep);
    setPhone(`+${rep.customer_phone.replace(/^\+/, '')}`);
    setName(rep.customer_name);
    if (rep.active_deal) {
      setTaskType('NEGOTIATE_DEAL');
      setTitle(rep.active_deal.title || `Follow up with ${rep.customer_name}`);
    } else {
      setTaskType('FOLLOW_UP');
      setTitle(`Follow up with ${rep.customer_name}`);
    }
    setInstructions(rep.pondo_suggestion || rep.next_recommended_action || '');
    if (isReportOptedOut(rep)) {
      setShowCreator(false);
      setBanner(
        `${rep.customer_name} opted out (STOP) — automated follow-ups are blocked unless the customer explicitly opts back in.`,
      );
      return;
    }
    setBanner(null);
    setShowCreator(true);
  }, []);

  useEffect(() => {
    if (!prefillCustomer) return;
    applyReportContext(prefillCustomer);
    onConsumePrefill?.();
  }, [prefillCustomer, applyReportContext, onConsumePrefill]);

  const loadAll = useCallback(async () => {
    setLoadState((current) => current === 'initial' ? current : 'refreshing');
    const [tasks, customerReports] = await Promise.allSettled([
      listWhatsAppSchedules(),
      listWhatsAppCustomerReports(),
    ]);
    if (tasks.status === 'fulfilled') setSchedules(tasks.value);
    if (customerReports.status === 'fulfilled') setReports(customerReports.value);
    setUnavailable({ schedules: tasks.status === 'rejected', reports: customerReports.status === 'rejected' });
    setLoadState('ready');
  }, []);

  useEffect(() => {
    void loadAll();
    const onChanged = () => {
      void loadAll();
    };
    window.addEventListener('pondo-kill-switch-changed', onChanged);
    return () => window.removeEventListener('pondo-kill-switch-changed', onChanged);
  }, [loadAll]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!phone.trim() || !title.trim() || isReportOptedOut(selectedContext)) return;
    let dealPayload:
      | {
          deal_title: string;
          asking_price: number;
          target_price: number;
          floor_price: number;
          currency: string;
        }
      | undefined;

    if (taskType === 'NEGOTIATE_DEAL') {
      const ask = Number(askingPrice);
      const target = Number(targetPrice);
      const floor = Number(floorPrice);
      if (!Number.isFinite(ask) || ask <= 0 || !Number.isFinite(target) || target <= 0 || !Number.isFinite(floor) || floor <= 0) {
        setBanner('Enter valid positive INR figures for Asking, Target, and Confidential Floor prices.');
        return;
      }
      if (floor > ask) {
        setBanner('Confidential floor price cannot exceed asking price.');
        return;
      }
      if (target < floor || target > ask) {
        setBanner('Target price must stay between Confidential Floor and Asking price.');
        return;
      }
      dealPayload = {
        deal_title: title.trim(),
        asking_price: ask,
        target_price: target,
        floor_price: floor,
        currency: 'INR',
      };
    }

    setCreating(true);
    setBanner(null);
    try {
      await createWhatsAppSchedule({
        customer_phone: phone.trim(),
        customer_name: name.trim(),
        title: title.trim(),
        instructions: instructions.trim() || title.trim(),
        task_type: taskType,
        schedule_text: scheduleText.trim() || 'at 11:00 AM',
        stop_on_customer_reply: taskType !== 'NEGOTIATE_DEAL',
        deal_payload: dealPayload,
      });
      setPhone('');
      setName('');
      setTitle('');
      setInstructions('');
      setSelectedContext(null);
      setShowCreator(false);
      setBanner('Task scheduled. Each personal WhatsApp message requires approval in WhatsApp Inbox.');
      await loadAll();
    } catch (err) {
      setBanner(err instanceof Error ? err.message : 'Failed to create scheduled task.');
    } finally {
      setCreating(false);
    }
  };

  const handleTaskAction = async (
    taskId: string,
    action: 'run' | 'pause' | 'resume' | 'cancel',
  ) => {
    setBusyTaskId(taskId);
    setBanner(null);
    try {
      if (action === 'run') await runNowWhatsAppSchedule(taskId);
      if (action === 'pause') await pauseWhatsAppSchedule(taskId);
      if (action === 'resume') await resumeWhatsAppSchedule(taskId);
      if (action === 'cancel') await cancelWhatsAppSchedule(taskId);
      await loadAll();
    } catch (err) {
      setBanner(err instanceof Error ? err.message : `Failed to ${action} scheduled task.`);
    } finally {
      setBusyTaskId(null);
    }
  };

  if (loadState === 'initial') return <ViewSkeleton view="automations" />;

  const activeCount = schedules.filter(
    (s) => s.status === 'scheduled' || s.status === 'awaiting_review',
  ).length;
  const selfRemindersCount = schedules.filter((s) => s.created_by === 'ai_self_reminder').length;
  const recurringCount = schedules.filter(
    (s) => s.schedule_mode !== 'once' && (s.status === 'scheduled' || s.status === 'awaiting_review'),
  ).length;

  return (
    <div className="space-y-5 pb-12 max-w-6xl mx-auto">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
        <div>
          <div className="flex items-center gap-2">
            <Zap className="w-5 h-5 text-brand-500" />
            <h1 className="text-2xl font-bold tracking-tight text-ivory">
              Automations
            </h1>
          </div>
          <p className="mt-1 max-w-prose text-sm leading-relaxed text-ivory-muted">
            Schedule WhatsApp follow-ups and manage recurring reminders. Customer intelligence reports live in WhatsApp Inbox.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() =>
              onOpenCustomerReports
                ? onOpenCustomerReports()
                : onNavigate?.('whatsapp-inbox')
            }
            className="inline-flex items-center gap-1.5 rounded-xl border border-bronze bg-canvas-overlay px-3 py-2 text-xs font-medium text-ivory hover:border-brand-500/60 transition-colors"
          >
            <FileBarChart2 className="w-3.5 h-3.5 text-brand-700" />
            Customer Reports
          </button>
          <button
            type="button"
            onClick={() => void loadAll()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-bronze bg-canvas-overlay px-3 py-2 text-xs font-medium text-ivory hover:border-brand-500/60 transition-colors"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
          <button
            type="button"
            aria-expanded={showCreator}
            onClick={() => setShowCreator((prev) => !prev)}
            className="inline-flex items-center gap-1.5 rounded-xl bg-brand-500 px-3.5 py-2 text-xs font-semibold text-ink hover:bg-brand-hover transition-colors"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>Schedule Task<span className="min-[360px]:inline max-[359px]:sr-only"> / Follow-up</span></span>
          </button>
        </div>
      </div>

      {/* KPI Cards */}
      <div className="grid grid-cols-2 gap-3 tabular-nums md:grid-cols-4">
        <div className="rounded-2xl border border-bronze bg-canvas-overlay p-4">
          <div className="flex items-center justify-between text-xs text-ivory-muted">
            <span>Active &amp; Queued</span>
            <CalendarClock className="w-4 h-4 text-brand-700" />
          </div>
          <p className="mt-1.5 text-2xl font-bold text-ivory">{unavailable.schedules ? '—' : activeCount}</p>
        </div>
        <div className="rounded-2xl border border-bronze bg-canvas-overlay p-4">
          <div className="flex items-center justify-between text-xs text-ivory-muted">
            <span>AI Self-Reminders</span>
            <Bot className="w-4 h-4 text-success-700" />
          </div>
          <p className="mt-1.5 text-2xl font-bold text-success-700">{unavailable.schedules ? '—' : selfRemindersCount}</p>
        </div>
        <div className="rounded-2xl border border-bronze bg-canvas-overlay p-4">
          <div className="flex items-center justify-between text-xs text-ivory-muted">
            <span>Recurring Loops</span>
            <Repeat className="w-4 h-4 text-brand-800" />
          </div>
          <p className="mt-1.5 text-2xl font-bold text-brand-800">{unavailable.schedules ? '—' : recurringCount}</p>
        </div>
        <button
          type="button"
          onClick={() =>
            onOpenCustomerReports
              ? onOpenCustomerReports()
              : onNavigate?.('whatsapp-inbox')
          }
          className="rounded-2xl border border-bronze bg-canvas-overlay p-4 text-left hover:border-brand-500/60 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-500"
        >
          <div className="flex items-center justify-between text-xs text-ivory-muted">
            <span>Customer Reports</span>
            <FileBarChart2 className="w-4 h-4 text-brand-700" />
          </div>
          <p className="mt-1.5 text-2xl font-bold text-ivory">{unavailable.reports ? '—' : reports.length}</p>
          <span className="mt-1 inline-flex items-center gap-1 text-xs font-medium text-brand-800">
            Open in WhatsApp Inbox
            <ArrowRight className="w-3 h-3" />
          </span>
        </button>
      </div>

      {banner && (
        <AnimatePresence>
          <motion.div
            initial={{ opacity: 0, y: -8, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -6 }}
            transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
            className="rounded-xl border border-brand-500/40 bg-brand-100/50 px-4 py-2.5 text-xs font-medium text-ivory flex items-center justify-between"
          >
            <span role="status">{banner}</span>
            <button
              type="button"
              onClick={() => setBanner(null)}
              className="text-ivory-muted hover:text-ivory text-xs font-medium"
            >
              Dismiss
            </button>
          </motion.div>
        </AnimatePresence>
      )}

      {/* Schedule Creator */}
      <AnimatePresence>
        {showCreator && (
          <motion.form
            initial={{ opacity: 0, y: -10, scale: 0.985 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -8, scale: 0.985 }}
            transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
            onSubmit={handleCreate}
            className="rounded-2xl border border-bronze bg-canvas-overlay p-4 sm:p-5 space-y-3 shadow-sm"
          >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-bold text-ivory flex items-center gap-1.5">
              <Sparkles className="w-4 h-4 text-brand-700" />
              Schedule Autonomous WhatsApp Action
            </h2>
            <span className="rounded-full border border-bronze bg-canvas-soft px-2.5 py-0.5 text-xs font-medium text-ivory-muted">
              Timezone: Asia/Kolkata (IST, UTC+05:30)
            </span>
          </div>

          {selectedContext && (
            <div
              className={`rounded-xl border p-3 text-xs space-y-1.5 ${
                isReportOptedOut(selectedContext)
                  ? 'border-danger-500/45 bg-danger-100/75 text-danger-700'
                  : 'border-brand-500/40 bg-brand-100/55 text-ivory'
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 font-semibold">
                  {isReportOptedOut(selectedContext) ? (
                    <Ban className="w-4 h-4 shrink-0" />
                  ) : (
                    <UserCheck className="w-4 h-4 text-brand-800 shrink-0" />
                  )}
                  Selected Contact: {selectedContext.customer_name} (+{selectedContext.customer_phone.replace(/^\+/, '')})
                </span>
                <button
                  type="button"
                  onClick={() => {
                    setSelectedContext(null);
                    setPhone('');
                    setName('');
                    setTitle('');
                    setInstructions('');
                  }}
                  className="text-xs font-semibold underline hover:opacity-80"
                >
                  Clear contact
                </button>
              </div>
              <p className="text-xs text-ivory-muted">
                Intent: <strong className="text-ivory">{selectedContext.detected_intent}</strong> · Language:{' '}
                <strong className="text-ivory">{selectedContext.communication_profile.language}</strong>
                {selectedContext.active_deal ? ` · Deal: ${selectedContext.active_deal.title}` : ''}
              </p>
              {isReportOptedOut(selectedContext) && (
                <p role="alert" className="font-semibold text-danger-700">
                  Scheduling disabled: this contact opted out (STOP).
                </p>
              )}
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <label htmlFor="schedule-phone" className="block text-xs font-semibold text-ivory mb-1">
                Client WhatsApp Number *
              </label>
              <input
                id="schedule-phone"
                type="tel"
                name="pondo_client_phone"
                autoComplete="off"
                data-lpignore="true"
                data-1p-ignore="true"
                data-form-type="other"
                required
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                placeholder="+919800000000"
                className="w-full rounded-xl border border-bronze bg-canvas-soft px-3 py-2 text-base sm:text-sm text-ivory placeholder:text-ivory-muted outline-none focus:border-brand-600"
              />
            </div>
            <div>
              <label htmlFor="schedule-name" className="block text-xs font-semibold text-ivory mb-1">
                Client Name
              </label>
              <input
                id="schedule-name"
                type="text"
                name="pondo_client_name"
                autoComplete="off"
                data-lpignore="true"
                data-1p-ignore="true"
                data-form-type="other"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Contact full name"
                className="w-full rounded-xl border border-bronze bg-canvas-soft px-3 py-2 text-base sm:text-sm text-ivory placeholder:text-ivory-muted outline-none focus:border-brand-600"
              />
            </div>
            <div>
              <label htmlFor="schedule-mode" className="block text-xs font-semibold text-ivory mb-1">
                Task Mode
              </label>
              <select
                id="schedule-mode"
                value={taskType}
                onChange={(e) => setTaskType(e.target.value as any)}
                className="w-full rounded-xl border border-bronze bg-canvas-soft px-3 py-2 text-base sm:text-sm text-ivory outline-none focus:border-brand-600"
              >
                <option value="FOLLOW_UP">Recurring Follow-up / Reminder</option>
                <option value="NEGOTIATE_DEAL">Scheduled Deal Negotiation</option>
                <option value="CUSTOM_TASK">Custom Outreach Task</option>
              </select>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label htmlFor="schedule-title" className="block text-xs font-semibold text-ivory mb-1">
                Task Title / Deal Name *
              </label>
              <input
                id="schedule-title"
                type="text"
                name="pondo_task_title"
                autoComplete="off"
                data-lpignore="true"
                data-1p-ignore="true"
                data-form-type="other"
                required
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Follow up or confirm site visit"
                className="w-full rounded-xl border border-bronze bg-canvas-soft px-3 py-2 text-base sm:text-sm text-ivory placeholder:text-ivory-muted outline-none focus:border-brand-600"
              />
            </div>
            <div>
              <label htmlFor="schedule-time" className="block text-xs font-semibold text-ivory mb-1">
                When &amp; Repeat Schedule
              </label>
              <input
                id="schedule-time"
                type="text"
                name="pondo_task_schedule"
                autoComplete="off"
                data-lpignore="true"
                data-1p-ignore="true"
                data-form-type="other"
                value={scheduleText}
                onChange={(e) => setScheduleText(e.target.value)}
                placeholder="e.g. Tomorrow at 11:00 AM, or Every day at 10 AM"
                className="w-full rounded-xl border border-bronze bg-canvas-soft px-3 py-2 text-base sm:text-sm text-ivory placeholder:text-ivory-muted outline-none focus:border-brand-600"
              />
              <p className="mt-1 text-xs font-medium text-brand-800">
                Mode: {describeScheduleRecurrence(scheduleText)}
              </p>
              <div className="mt-2 flex flex-wrap gap-2">
                {TIME_PRESETS.map((preset) => (
                  <button
                    key={preset}
                    type="button"
                    onClick={() => setScheduleText(preset)}
                    aria-pressed={scheduleText === preset}
                    className="rounded-lg border border-bronze bg-canvas-soft px-2.5 py-1 text-xs aria-pressed:border-brand-600 aria-pressed:bg-brand-100 aria-pressed:font-semibold text-ivory-muted hover:text-ivory hover:border-brand-400"
                  >
                    {preset}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {taskType === 'NEGOTIATE_DEAL' && (
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 rounded-xl border border-bronze-faint bg-canvas-soft/60 p-3">
              <div>
                <label htmlFor="schedule-asking" className="block text-xs font-semibold text-ivory mb-1">
                  Asking Price (INR)
                </label>
                <input
                  id="schedule-asking"
                  type="number"
                  value={askingPrice}
                  onChange={(e) => setAskingPrice(e.target.value)}
                  className="w-full rounded-lg border border-bronze bg-canvas-overlay px-2.5 py-1.5 text-base sm:text-sm text-ivory outline-none"
                />
              </div>
              <div>
                <label htmlFor="schedule-target" className="block text-xs font-semibold text-ivory mb-1">
                  Target Price (INR)
                </label>
                <input
                  id="schedule-target"
                  type="number"
                  value={targetPrice}
                  onChange={(e) => setTargetPrice(e.target.value)}
                  className="w-full rounded-lg border border-bronze bg-canvas-overlay px-2.5 py-1.5 text-base sm:text-sm text-ivory outline-none"
                />
              </div>
              <div>
                <label htmlFor="schedule-floor" className="block text-xs font-semibold text-ivory mb-1">
                  Confidential Floor (INR)
                </label>
                <input
                  id="schedule-floor"
                  type="number"
                  value={floorPrice}
                  onChange={(e) => setFloorPrice(e.target.value)}
                  className="w-full rounded-lg border border-bronze bg-canvas-overlay px-2.5 py-1.5 text-base sm:text-sm text-ivory outline-none"
                />
              </div>
            </div>
          )}

          <div>
            <label htmlFor="schedule-instructions" className="block text-xs font-semibold text-ivory mb-1">
              Instructions / Goal for AI
            </label>
            <textarea
              id="schedule-instructions"
              rows={2}
              value={instructions}
              onChange={(e) => setInstructions(e.target.value)}
              placeholder="Explain calmly in their language what PONDO should ask, negotiate, or confirm..."
              className="w-full rounded-xl border border-bronze bg-canvas-soft px-3 py-2 text-base sm:text-sm text-ivory placeholder:text-ivory-muted outline-none focus:border-brand-600"
            />
          </div>

          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowCreator(false)}
              className="rounded-xl border border-bronze px-3.5 py-1.5 text-xs text-ivory-muted hover:text-ivory"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={creating || isReportOptedOut(selectedContext)}
              className="rounded-xl bg-brand-500 px-4 py-1.5 text-xs font-semibold text-ink hover:bg-brand-hover disabled:opacity-50"
            >
              {creating ? 'Scheduling…' : 'Save Schedule'}
            </button>
          </div>
          </motion.form>
        )}
      </AnimatePresence>

      {/* Content */}
      {unavailable.schedules ? (
        <div role="alert" className="rounded-2xl border border-bronze bg-canvas-soft p-6 text-sm text-ivory-muted">
          Couldn’t load scheduled tasks.
          <button onClick={() => void loadAll()} className="ml-2 font-semibold text-brand-800 underline">Try again</button>
        </div>
      ) : schedules.length === 0 ? (
        <div className="rounded-2xl border border-bronze bg-canvas-overlay p-10 text-center space-y-3">
          <CalendarClock className="w-10 h-10 text-brand-500/70 mx-auto" />
          <h3 className="text-sm font-bold text-ivory">No Scheduled Tasks or Self-Reminders Yet</h3>
          <p className="text-xs text-ivory-muted max-w-lg mx-auto leading-relaxed">
            Tell PONDO AI in Chat things like{' '}
            <span className="text-ivory font-medium">
              &quot;Follow up with a contact at 11 a.m. in IST&quot;
            </span>{' '}
            or click <strong>Schedule Task / Follow-up</strong> above. When a WhatsApp customer asks to be messaged later, PONDO also creates self-reminders automatically!
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {schedules.map((task) => {
            const isBusy = busyTaskId === task.id;
            const badge = STATUS_BADGE[task.status] || STATUS_BADGE.scheduled;
            return (
              <motion.div
                key={task.id}
                initial={{ opacity: 0, y: 8, scale: 0.985 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
                className="rounded-2xl border border-bronze bg-canvas-overlay p-4 flex flex-wrap items-start justify-between gap-4 hover:border-brand-400/60 transition-colors"
              >
                <div className="space-y-1.5 min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-sm font-bold text-ivory">{task.title}</h3>
                    <span className={`rounded-full border px-2.5 py-0.5 text-xs font-semibold capitalize ${badge}`}>
                      {String(task.status).replace('_', ' ')}
                    </span>
                    <span className="rounded-full border border-bronze bg-canvas-soft px-2.5 py-0.5 text-xs text-ivory-muted">
                      {task.created_by === 'ai_self_reminder' ? 'AI Self-Reminder' : 'Scheduled Task'}
                    </span>
                    <span className="rounded-full border border-bronze bg-canvas-soft px-2.5 py-0.5 text-xs text-brand-800 font-medium capitalize">
                      {task.schedule_mode}
                      {task.interval_minutes && task.schedule_mode === 'interval'
                        ? ` (${task.interval_minutes}m)`
                        : ''}
                      {' · '}
                      runs {task.run_count}/{task.max_runs ?? '∞'}
                    </span>
                  </div>

                  <p className="text-xs text-ivory-muted">
                    Client:{' '}
                    <strong className="text-ivory">
                      {task.customer_name || `+${task.customer_phone}`}
                    </strong>{' '}
                    (<span className="font-mono">+{task.customer_phone.replace(/^\+/, '')}</span>)
                    {' · '}
                    Next Run:{' '}
                    <strong className="text-ivory">
                      {safeAsUtc(task.next_run_at).toLocaleString()}
                    </strong>
                  </p>

                  {task.instructions && (
                    <p className="text-xs text-ivory">{task.instructions}</p>
                  )}

                  {String(task.status) === 'awaiting_review' && onNavigate && (
                    <button className="text-sm underline" onClick={() => onNavigate('whatsapp-inbox')}>Open WhatsApp Inbox to review</button>
                  )}
                  {task.last_result && (
                    <p className="text-xs text-success-700 inline-flex items-center gap-1">
                      <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                      {task.last_result}
                    </p>
                  )}
                  {task.last_error && (
                    <p className="text-xs text-danger-700 font-medium">Error: {task.last_error}</p>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                  {task.status === 'scheduled' && (
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleTaskAction(task.id, 'run')}
                      className="inline-flex items-center gap-1 rounded-xl bg-brand-500 px-3 py-1.5 text-xs font-semibold text-ink hover:bg-brand-hover disabled:opacity-50"
                    >
                      <Play className="w-3 h-3" />
                      {personal ? 'Prepare for review' : 'Run now'}
                    </button>
                  )}
                  {task.status === 'scheduled' ? (
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleTaskAction(task.id, 'pause')}
                      className="inline-flex items-center gap-1 rounded-xl border border-bronze bg-canvas-soft px-2.5 py-1.5 text-xs font-medium text-ivory hover:border-warning-500"
                    >
                      <Pause className="w-3 h-3" />
                      Pause
                    </button>
                  ) : task.status === 'paused' ? (
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleTaskAction(task.id, 'resume')}
                      className="inline-flex items-center gap-1 rounded-xl border border-bronze bg-canvas-soft px-2.5 py-1.5 text-xs font-medium text-success-700 hover:border-success-500"
                    >
                      <Play className="w-3 h-3" />
                      Resume
                    </button>
                  ) : null}
                  {task.status !== 'cancelled' && task.status !== 'completed' && (
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleTaskAction(task.id, 'cancel')}
                      className="inline-flex items-center gap-1 rounded-xl border border-bronze bg-canvas-soft px-2.5 py-1.5 text-xs font-medium text-danger-700 hover:border-danger-500"
                    >
                      <Trash2 className="w-3 h-3" />
                      Cancel
                    </button>
                  )}
                </div>
              </motion.div>
            );
          })}
        </div>
      )}
    </div>
  );
}
