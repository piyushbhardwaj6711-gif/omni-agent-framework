import { useCallback, useEffect, useState } from 'react';
import ViewSkeleton from '../../shared/components/ViewSkeleton';
import { motion, AnimatePresence } from 'framer-motion';
import {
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
  Zap,
} from 'lucide-react';
import type { View } from '../../shared/components/Sidebar';
import {
  cancelWhatsAppSchedule,
  createWhatsAppSchedule,
  listWhatsAppCustomerReports,
  listWhatsAppSchedules,
  pauseWhatsAppSchedule,
  refreshWhatsAppCustomerReport,
  resumeWhatsAppSchedule,
  runNowWhatsAppSchedule,
} from '../../services/connectors';
import type {
  CustomerIntelligenceReport,
  WhatsAppScheduledTask,
} from '../../services/connectorTypes';
import CustomerReportsPanel from '../whatsapp/CustomerReportsPanel';

interface AutomationsViewProps {
  onNavigate?: (view: View) => void;
}

const TIME_PRESETS = [
  'Tomorrow at 11:00 AM',
  'At 11:00 AM daily',
  'Every 2 hours',
  'In 30 minutes',
];

const STATUS_BADGE: Record<string, string> = {
  scheduled: 'border-brand-500/40 bg-brand-100/70 text-brand-700',
  completed: 'border-success-500/40 bg-success-100/60 text-success-600',
  paused: 'border-warning-500/40 bg-warning-100/60 text-warning-700',
  cancelled: 'border-bronze bg-canvas-soft text-ivory-faint',
  failed: 'border-danger-500/40 bg-danger-100/60 text-danger-500',
};

export default function AutomationsView({ onNavigate }: AutomationsViewProps) {
  const [activeTab, setActiveTab] = useState<'schedules' | 'reports'>('schedules');
  const [schedules, setSchedules] = useState<WhatsAppScheduledTask[]>([]);
  const [reports, setReports] = useState<CustomerIntelligenceReport[]>([]);
  const [loadState, setLoadState] = useState<'initial' | 'refreshing' | 'ready'>('initial');
  const [unavailable, setUnavailable] = useState({ schedules: false, reports: false });
  const loading = loadState !== 'ready';
  const [showCreator, setShowCreator] = useState(false);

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
    if (!phone.trim() || !title.trim()) return;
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
        deal_payload:
          taskType === 'NEGOTIATE_DEAL'
            ? {
                deal_title: title.trim(),
                asking_price: Number(askingPrice) || 10000000,
                target_price: Number(targetPrice) || 9500000,
                floor_price: Number(floorPrice) || 9000000,
                currency: 'INR',
              }
            : undefined,
      });
      setPhone('');
      setName('');
      setTitle('');
      setInstructions('');
      setShowCreator(false);
      setBanner('Scheduled task saved — PONDO will wake up and execute automatically at the set time.');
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
    try {
      if (action === 'run') await runNowWhatsAppSchedule(taskId);
      if (action === 'pause') await pauseWhatsAppSchedule(taskId);
      if (action === 'resume') await resumeWhatsAppSchedule(taskId);
      if (action === 'cancel') await cancelWhatsAppSchedule(taskId);
      await loadAll();
    } finally {
      setBusyTaskId(null);
    }
  };

  if (loadState === 'initial') return <ViewSkeleton view="automations" />;

  const activeCount = schedules.filter((s) => s.status === 'scheduled').length;
  const selfRemindersCount = schedules.filter((s) => s.created_by === 'ai_self_reminder').length;
  const recurringCount = schedules.filter((s) => s.schedule_mode !== 'once' && s.status === 'scheduled').length;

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
            Schedule WhatsApp follow-ups, manage recurring reminders, and review customer reports.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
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
            aria-expanded={showCreator && activeTab === 'schedules'}
            onClick={() => {
              setActiveTab('schedules');
              setShowCreator((prev) => !prev);
            }}
            className="inline-flex items-center gap-1.5 rounded-xl bg-brand-500 px-3.5 py-2 text-xs font-semibold text-ivory hover:bg-brand-600 transition-colors"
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
            <span>Scheduled Tasks</span>
            <CalendarClock className="w-4 h-4 text-brand-500" />
          </div>
          <p className="mt-1.5 text-2xl font-bold text-ivory">{unavailable.schedules ? '—' : activeCount}</p>
        </div>
        <div className="rounded-2xl border border-bronze bg-canvas-overlay p-4">
          <div className="flex items-center justify-between text-xs text-ivory-muted">
            <span>AI Self-Reminders</span>
            <Bot className="w-4 h-4 text-success-500" />
          </div>
          <p className="mt-1.5 text-2xl font-bold text-success-700">{unavailable.schedules ? '—' : selfRemindersCount}</p>
        </div>
        <div className="rounded-2xl border border-bronze bg-canvas-overlay p-4">
          <div className="flex items-center justify-between text-xs text-ivory-muted">
            <span>Recurring Loops</span>
            <Repeat className="w-4 h-4 text-brand-600" />
          </div>
          <p className="mt-1.5 text-2xl font-bold text-brand-600">{unavailable.schedules ? '—' : recurringCount}</p>
        </div>
        <div className="rounded-2xl border border-bronze bg-canvas-overlay p-4">
          <div className="flex items-center justify-between text-xs text-ivory-muted">
            <span>Customer Reports</span>
            <FileBarChart2 className="w-4 h-4 text-brand-500" />
          </div>
          <p className="mt-1.5 text-2xl font-bold text-ivory">{unavailable.reports ? '—' : reports.length}</p>
        </div>
      </div>

      {/* Tab Switcher */}
      <div role="group" aria-label="Automation views" className="inline-flex max-w-full rounded-xl border border-bronze bg-canvas-soft p-1 text-xs">
        <button
          type="button"
          aria-pressed={activeTab === 'schedules'}
          onClick={() => setActiveTab('schedules')}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 font-semibold transition-colors ${
            activeTab === 'schedules'
              ? 'bg-brand-500 text-ivory'
              : 'text-ivory-muted hover:text-ivory'
          }`}
        >
          <CalendarClock className="w-3.5 h-3.5" />
          Scheduled Tasks{!unavailable.schedules && ` (${schedules.length})`}
        </button>
        <button
          type="button"
          aria-pressed={activeTab === 'reports'}
          onClick={() => setActiveTab('reports')}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 font-semibold transition-colors ${
            activeTab === 'reports'
              ? 'bg-brand-500 text-ivory'
              : 'text-ivory-muted hover:text-ivory'
          }`}
        >
          <FileBarChart2 className="w-3.5 h-3.5" />
          Customer Reports{!unavailable.reports && ` (${reports.length})`}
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
              className="text-ivory-muted hover:text-ivory text-[11px]"
            >
              Dismiss
            </button>
          </motion.div>
        </AnimatePresence>
      )}

      {/* Schedule Creator */}
      <AnimatePresence>
        {showCreator && activeTab === 'schedules' && (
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
              <Sparkles className="w-4 h-4 text-brand-500" />
              Schedule Autonomous WhatsApp Action
            </h2>
            <span className="text-[11px] text-ivory-faint">
              Timezone: IST (Asia/Kolkata)
            </span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <label htmlFor="schedule-phone" className="block text-[11px] text-ivory-muted mb-1">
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
                placeholder="+919822001122"
                className="w-full rounded-xl border border-bronze bg-canvas-soft px-3 py-2 text-base sm:text-xs text-ivory outline-none focus:border-brand-500"
              />
            </div>
            <div>
              <label htmlFor="schedule-name" className="block text-[11px] text-ivory-muted mb-1">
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
                placeholder="Rahul"
                className="w-full rounded-xl border border-bronze bg-canvas-soft px-3 py-2 text-base sm:text-xs text-ivory outline-none focus:border-brand-500"
              />
            </div>
            <div>
              <label htmlFor="schedule-mode" className="block text-[11px] text-ivory-muted mb-1">
                Task Mode
              </label>
              <select
                id="schedule-mode"
                value={taskType}
                onChange={(e) => setTaskType(e.target.value as any)}
                className="w-full rounded-xl border border-bronze bg-canvas-soft px-3 py-2 text-xs text-ivory outline-none focus:border-brand-500"
              >
                <option value="FOLLOW_UP">Recurring Follow-up / Reminder</option>
                <option value="NEGOTIATE_DEAL">Scheduled Deal Negotiation</option>
                <option value="CUSTOM_TASK">Custom Outreach Task</option>
              </select>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label htmlFor="schedule-title" className="block text-[11px] text-ivory-muted mb-1">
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
                placeholder="Negotiate Skyline 3BHK / Confirm site visit"
                className="w-full rounded-xl border border-bronze bg-canvas-soft px-3 py-2 text-base sm:text-xs text-ivory outline-none focus:border-brand-500"
              />
            </div>
            <div>
              <label htmlFor="schedule-time" className="block text-[11px] text-ivory-muted mb-1">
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
                placeholder="e.g. Tomorrow at 11:00 AM, or Every day at 10 AM, or Every 2 hours"
                className="w-full rounded-xl border border-bronze bg-canvas-soft px-3 py-2 text-base sm:text-xs text-ivory outline-none focus:border-brand-500"
              />
              <div className="mt-2 flex flex-wrap gap-2">
                {TIME_PRESETS.map((preset) => (
                  <button
                    key={preset}
                    type="button"
                    onClick={() => setScheduleText(preset)}
                    aria-pressed={scheduleText === preset}
                    className="rounded-lg border border-bronze bg-canvas-soft px-2 text-xs aria-pressed:border-brand-600 aria-pressed:bg-brand-100 text-ivory-muted hover:text-ivory hover:border-brand-400"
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
                <label htmlFor="schedule-asking" className="block text-[10px] text-ivory-muted mb-1">
                  Asking Price (INR)
                </label>
                <input
                  id="schedule-asking"
                  type="number"
                  value={askingPrice}
                  onChange={(e) => setAskingPrice(e.target.value)}
                  className="w-full rounded-lg border border-bronze bg-canvas-overlay px-2.5 py-1.5 text-xs text-ivory outline-none"
                />
              </div>
              <div>
                <label htmlFor="schedule-target" className="block text-[10px] text-ivory-muted mb-1">
                  Target Price (INR)
                </label>
                <input
                  id="schedule-target"
                  type="number"
                  value={targetPrice}
                  onChange={(e) => setTargetPrice(e.target.value)}
                  className="w-full rounded-lg border border-bronze bg-canvas-overlay px-2.5 py-1.5 text-xs text-ivory outline-none"
                />
              </div>
              <div>
                <label htmlFor="schedule-floor" className="block text-[10px] text-ivory-muted mb-1">
                  Confidential Floor (INR)
                </label>
                <input
                  id="schedule-floor"
                  type="number"
                  value={floorPrice}
                  onChange={(e) => setFloorPrice(e.target.value)}
                  className="w-full rounded-lg border border-bronze bg-canvas-overlay px-2.5 py-1.5 text-xs text-ivory outline-none"
                />
              </div>
            </div>
          )}

          <div>
            <label htmlFor="schedule-instructions" className="block text-[11px] text-ivory-muted mb-1">
              Instructions / Goal for AI
            </label>
            <textarea
              id="schedule-instructions"
              rows={2}
              value={instructions}
              onChange={(e) => setInstructions(e.target.value)}
              placeholder="Explain calmly in their language what PONDO should ask, negotiate, or confirm..."
              className="w-full rounded-xl border border-bronze bg-canvas-soft px-3 py-2 text-xs text-ivory outline-none focus:border-brand-500"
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
              disabled={creating}
              className="rounded-xl bg-brand-500 px-4 py-1.5 text-xs font-semibold text-ivory hover:bg-brand-600 disabled:opacity-50"
            >
              {creating ? 'Scheduling…' : 'Save Schedule'}
            </button>
          </div>
          </motion.form>
        )}
      </AnimatePresence>

      {/* Content */}
      {unavailable[activeTab] ? (
        <div role="alert" className="rounded-2xl border border-bronze bg-canvas-soft p-6 text-sm text-ivory-muted">
          Couldn’t load {activeTab === 'reports' ? 'customer reports' : 'scheduled tasks'}.
          <button onClick={() => void loadAll()} className="ml-2 font-semibold text-brand-800 underline">Try again</button>
        </div>
      ) : activeTab === 'reports' ? (
        <div className="rounded-2xl border border-bronze bg-canvas-overlay overflow-hidden flex min-h-[420px]">
          <CustomerReportsPanel
            reports={reports}
            loading={loading}
            onRefreshAll={loadAll}
            onRefreshOne={async (cid) => {
              await refreshWhatsAppCustomerReport(cid);
              await loadAll();
            }}
            onOpenConversation={
              onNavigate ? () => onNavigate('whatsapp-inbox') : undefined
            }
            onScheduleCustomer={(rep) => {
              setActiveTab('schedules');
              setShowCreator(true);
              setPhone(`+${rep.customer_phone.replace(/^\+/, '')}`);
              setName(rep.customer_name);
              setTitle(`Follow up with ${rep.customer_name}`);
              setInstructions(rep.next_recommended_action);
            }}
          />
        </div>
      ) : schedules.length === 0 ? (
        <div className="rounded-2xl border border-bronze bg-canvas-overlay p-10 text-center space-y-3">
          <CalendarClock className="w-10 h-10 text-brand-500/70 mx-auto" />
          <h3 className="text-sm font-bold text-ivory">No Scheduled Tasks or Self-Reminders Yet</h3>
          <p className="text-xs text-ivory-muted max-w-lg mx-auto leading-relaxed">
            Tell PONDO AI in Chat things like{' '}
            <span className="text-ivory font-medium">
              &quot;Negotiate with Rahul +919822001122 at 11 a.m. asking 1 Cr floor 90L&quot;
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
                    <span className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase ${badge}`}>
                      {task.status}
                    </span>
                    <span className="rounded-full border border-bronze-faint bg-canvas-soft px-2 py-0.5 text-[10px] text-ivory-muted">
                      {task.created_by === 'ai_self_reminder' ? '🤖 AI Self-Reminder' : '👤 Scheduled Order'}
                    </span>
                    <span className="rounded-full border border-bronze-faint bg-canvas-soft px-2 py-0.5 text-[10px] text-brand-600 font-medium capitalize">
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
                      {new Date(task.next_run_at + (task.next_run_at.endsWith('Z') ? '' : 'Z')).toLocaleString()}
                    </strong>
                  </p>

                  {task.instructions && (
                    <p className="text-xs text-ivory">{task.instructions}</p>
                  )}

                  {task.last_result && (
                    <p className="text-[11px] text-success-600 inline-flex items-center gap-1">
                      <CheckCircle2 className="w-3 h-3 shrink-0" />
                      {task.last_result}
                    </p>
                  )}
                  {task.last_error && (
                    <p className="text-[11px] text-danger-400">Error: {task.last_error}</p>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                  {task.status === 'scheduled' && (
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleTaskAction(task.id, 'run')}
                      className="inline-flex items-center gap-1 rounded-xl bg-brand-500 px-3 py-1.5 text-[11px] font-semibold text-ivory hover:bg-brand-600 disabled:opacity-50"
                    >
                      <Play className="w-3 h-3" />
                      Run Now
                    </button>
                  )}
                  {task.status === 'scheduled' ? (
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleTaskAction(task.id, 'pause')}
                      className="inline-flex items-center gap-1 rounded-xl border border-bronze bg-canvas-soft px-2.5 py-1.5 text-[11px] font-medium text-ivory hover:border-warning-500"
                    >
                      <Pause className="w-3 h-3" />
                      Pause
                    </button>
                  ) : task.status === 'paused' ? (
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleTaskAction(task.id, 'resume')}
                      className="inline-flex items-center gap-1 rounded-xl border border-bronze bg-canvas-soft px-2.5 py-1.5 text-[11px] font-medium text-success-500 hover:border-success-500"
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
                      className="inline-flex items-center gap-1 rounded-xl border border-bronze bg-canvas-soft px-2.5 py-1.5 text-[11px] font-medium text-danger-400 hover:border-danger-400"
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
