import { useEffect, useMemo, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import {
  ArrowLeft,
  ArrowRight,
  Check,
  Info,
  Loader2,
  Lock,
  Sparkles,
} from 'lucide-react';
import { createAgent, updateAgent } from '../../services/agents';
import type {
  Agent,
  AgentCatalog,
  AgentInput,
  CatalogEntry,
} from '../../services/agentTypes';
import { ApiError } from '../../services/api';

interface AgentWizardProps {
  catalog: AgentCatalog;
  /** When provided the wizard edits this draft/paused agent. */
  initial?: Agent | null;
  onCancel: () => void;
  onSaved: (agent: Agent) => void;
}

interface DraftState {
  name: string;
  description: string;
  purpose: string;
  instructions: string;
  capabilities: string[];
  channel: string;
  autonomy: string;
}

const STEPS = [
  { id: 'identity', label: 'Identity' },
  { id: 'instructions', label: 'Instructions' },
  { id: 'capabilities', label: 'Capabilities' },
  { id: 'delivery', label: 'Delivery' },
  { id: 'review', label: 'Review' },
] as const;

type StepId = (typeof STEPS)[number]['id'];

function defaultDraft(catalog: AgentCatalog): DraftState {
  const channel =
    catalog.channels.find((entry) => entry.available)?.id ??
    catalog.channels[0]?.id ??
    'internal_chat';
  const autonomy =
    catalog.autonomy.find((entry) => entry.available)?.id ??
    catalog.autonomy[0]?.id ??
    'suggest';
  return {
    name: '',
    description: '',
    purpose: '',
    instructions: '',
    capabilities: [],
    channel,
    autonomy,
  };
}

function draftFromAgent(agent: Agent): DraftState {
  return {
    name: agent.name,
    description: agent.description,
    purpose: agent.purpose,
    instructions: agent.instructions,
    capabilities: [...agent.capabilities],
    channel: agent.channel,
    autonomy: agent.autonomy,
  };
}

function starterInstructions(name: string): string {
  const agentName = name.trim() || 'this workspace agent';
  return `You are ${agentName}, an AI assistant for this business.

Goals:
- Answer customer questions using workspace data only.
- Help customers shortlist properties and understand EMI and affordability.
- Offer site visits and hand hot leads to the sales team.

Tone: warm, concise and professional. Reply in the customer's language, including natural Hinglish when they use it.

Boundaries:
- Never invent inventory, prices, availability or approvals.
- Never confirm a booking, payment or discount without a human decision.
- Escalate to a human for legal questions, price exceptions or complaints.`;
}

function localIssues(draft: DraftState): string[] {
  const issues: string[] = [];
  if (draft.name.trim().length < 2) issues.push('Add an agent name (2+ characters).');
  if (draft.description.trim().length < 10)
    issues.push('Describe the agent in at least 10 characters.');
  if (draft.purpose.trim().length < 10)
    issues.push('State the agent’s job in at least 10 characters.');
  if (draft.instructions.trim().length < 20)
    issues.push('Add instructions covering tone, boundaries and escalation.');
  if (draft.capabilities.length === 0)
    issues.push('Enable at least one capability.');
  return issues;
}

function labelFor(entries: CatalogEntry[], id: string): string {
  return entries.find((entry) => entry.id === id)?.label ?? id;
}

export default function AgentWizard({
  catalog,
  initial = null,
  onCancel,
  onSaved,
}: AgentWizardProps) {
  const editing = initial !== null;
  const [step, setStep] = useState<StepId>('identity');
  const [direction, setDirection] = useState(1);
  const [draft, setDraft] = useState<DraftState>(
    initial ? draftFromAgent(initial) : defaultDraft(catalog),
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [nameTouched, setNameTouched] = useState(false);
  const [showAllCaps, setShowAllCaps] = useState(false);

  const stepIndex = STEPS.findIndex((entry) => entry.id === step);
  const currentStepButton = useRef<HTMLButtonElement>(null);
  const previousStep = useRef(step);
  useEffect(() => {
    if (previousStep.current !== step) currentStepButton.current?.focus();
    previousStep.current = step;
  }, [step]);
  const issues = useMemo(() => localIssues(draft), [draft]);
  const canName = draft.name.trim().length >= 2;
  const showNameError = nameTouched && !canName;

  const update = <K extends keyof DraftState>(key: K, value: DraftState[K]) => {
    setDraft((current) => ({ ...current, [key]: value }));
  };

  const toggleCapability = (id: string) => {
    setDraft((current) => ({
      ...current,
      capabilities: current.capabilities.includes(id)
        ? current.capabilities.filter((item) => item !== id)
        : [...current.capabilities, id],
    }));
  };

  const goNext = () => {
    const next = STEPS[stepIndex + 1];
    if (next) {
      setDirection(1);
      setStep(next.id);
    }
  };

  const goBack = () => {
    if (stepIndex === 0) {
      onCancel();
      return;
    }
    const previous = STEPS[stepIndex - 1];
    if (previous) {
      setDirection(-1);
      setStep(previous.id);
    }
  };

  const submit = async () => {
    if (!canName || saving) return;
    setSaving(true);
    setError(null);
    const payload: AgentInput = {
      name: draft.name.trim(),
      description: draft.description.trim(),
      purpose: draft.purpose.trim(),
      instructions: draft.instructions.trim(),
      capabilities: draft.capabilities,
      channel: draft.channel,
      autonomy: draft.autonomy,
    };
    try {
      const saved = editing && initial
        ? await updateAgent(initial.id, payload)
        : await createAgent(payload);
      onSaved(saved);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : 'Could not save this agent. Check your connection and try again.',
      );
    } finally {
      setSaving(false);
    }
  };

  const visibleCapabilities = showAllCaps
    ? catalog.capabilities
    : catalog.capabilities.filter((entry) => entry.available);
  const unavailableCount = catalog.capabilities.filter((entry) => !entry.available).length;

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.18 }}
      className="max-w-4xl mx-auto pb-16"
    >
      <div className="flex items-center justify-between gap-4">
        <div>
          <button
            type="button"
            onClick={onCancel}
            className="inline-flex items-center gap-1.5 text-xs text-ivory-muted hover:text-ivory transition-colors"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            All agents
          </button>
          <h1 className="mt-2 text-2xl font-bold text-ivory tracking-tight break-words">
            {editing ? `Edit ${initial?.name}` : 'Build an agent'}
          </h1>
          <p className="mt-1 text-sm text-ivory-muted">
            Saved as a draft first. Publishing snapshots an immutable version.
          </p>
        </div>
        <span className="hidden sm:inline-flex items-center gap-1.5 text-[11px] text-ivory-faint">
          <Lock className="w-3.5 h-3.5" />
          Workspace-scoped
        </span>
      </div>

      {/* Step rail */}
      <ol aria-label="Agent setup progress" className="mt-6 grid grid-cols-5 gap-1 rounded-2xl border border-bronze bg-canvas-soft p-1.5 sm:gap-2">
        {STEPS.map((entry, index) => {
          const state =
            index < stepIndex ? 'done' : index === stepIndex ? 'current' : 'todo';
          return (
            <li key={entry.id} className="min-w-0">
              <button
                type="button"
                onClick={() => {
                  if (index <= stepIndex) {
                    setDirection(index < stepIndex ? -1 : 1);
                    setStep(entry.id);
                  }
                }}
                disabled={index > stepIndex}
                ref={state === 'current' ? currentStepButton : undefined}
                aria-current={state === 'current' ? 'step' : undefined}
                aria-label={`Step ${index + 1} of ${STEPS.length}, ${entry.label}${state === 'done' ? ', completed' : ''}`}
                className={`flex h-full w-full flex-col items-center justify-center gap-1 rounded-xl px-1 py-2 text-[11px] font-medium transition-colors sm:gap-2 sm:text-xs xl:flex-row ${
                  state === 'current'
                    ? 'bg-brand-100 text-brand-800 ring-1 ring-inset ring-brand-200'
                    : state === 'done'
                      ? 'text-ivory hover:bg-canvas-raised'
                      : 'text-ivory-muted cursor-default'
                }`}
              >
                <span
                  className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold tabular-nums ${
                    state === 'done'
                      ? 'bg-success-100 text-success-700'
                      : state === 'current'
                        ? 'bg-brand-500 text-ink'
                        : 'bg-canvas-raised text-ivory-faint'
                  }`}
                >
                  {state === 'done' ? <Check className="w-2.5 h-2.5" /> : index + 1}
                </span>
                <span className="hidden min-[440px]:inline">{entry.label}</span>
              </button>
            </li>
          );
        })}
      </ol>

      <p aria-live="polite" className="mt-3 text-sm font-semibold text-brand-800 min-[440px]:sr-only">
        Step {stepIndex + 1} of {STEPS.length} · {STEPS[stepIndex].label}
      </p>
      <div className="mt-4 rounded-2xl border border-bronze bg-canvas-soft p-4 shadow-card sm:p-7">
        <motion.div
          key={step}
          initial={{ opacity: 0, x: direction * 12 }}
          animate={{ opacity: 1, x: 0 }}
          transition={{ duration: 0.24, ease: [0.22, 1, 0.36, 1] }}
        >
        {step === 'identity' && (
          <div className="space-y-5">
            <div>
              <label htmlFor="agent-name" className="block text-xs font-semibold text-ivory-muted uppercase tracking-wider">
                Agent name
              </label>
              <input
                id="agent-name"
                name="pondo_agent_name"
                type="text"
                autoComplete="off"
                data-lpignore="true"
                data-1p-ignore="true"
                data-form-type="other"
                aria-describedby="agent-name-help"
                aria-invalid={showNameError || undefined}
                onBlur={() => setNameTouched(true)}
                value={draft.name}
                onChange={(e) => update('name', e.target.value)}
                maxLength={120}
                placeholder="e.g. Ananya — Buyer Qualification Agent"
                className="form-control mt-2"
              />
              <p
                id="agent-name-help"
                aria-live="polite"
                className={showNameError ? 'mt-1 text-xs text-danger-700' : 'mt-1 text-xs text-ivory-muted'}
              >
                {showNameError ? 'Enter at least 2 characters to save this draft.' : 'Use a unique name with at least 2 characters.'}
              </p>
            </div>
            <div>
              <label htmlFor="agent-purpose" className="block text-xs font-semibold text-ivory-muted uppercase tracking-wider">
                One-line purpose
              </label>
              <input
                id="agent-purpose"
                name="pondo_agent_purpose"
                type="text"
                autoComplete="off"
                data-lpignore="true"
                data-1p-ignore="true"
                data-form-type="other"
                value={draft.purpose}
                onChange={(e) => update('purpose', e.target.value)}
                maxLength={300}
                placeholder="Qualify inbound buyers and book site visits"
                className="form-control mt-2"
              />
            </div>
            <div>
              <label htmlFor="agent-description" className="block text-xs font-semibold text-ivory-muted uppercase tracking-wider">
                Description
              </label>
              <textarea
                id="agent-description"
                value={draft.description}
                onChange={(e) => update('description', e.target.value)}
                maxLength={600}
                rows={3}
                placeholder="What this agent handles, who it serves, and where it hands off to a human."
                className="form-control mt-2 resize-y"
              />
            </div>
          </div>
        )}

        {step === 'instructions' && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h2 id="agent-instructions-label" className="text-sm font-semibold text-ivory">Operating instructions</h2>
                <p className="mt-1 text-xs text-ivory-muted max-w-xl">
                  Define goals, tone and hard boundaries. These instructions are
                  stored with the agent and snapshotted on publish.
                </p>
              </div>
              {draft.instructions.trim().length === 0 && (
                <button
                  type="button"
                  onClick={() => update('instructions', starterInstructions(draft.name))}
                  className="inline-flex items-center gap-1.5 rounded-full border border-bronze px-3 py-1.5 text-[11px] text-brand-700 hover:border-brand-500/50 transition-colors"
                >
                  <Sparkles className="w-3.5 h-3.5" />
                  Use starter template
                </button>
              )}
            </div>
            <textarea
              aria-labelledby="agent-instructions-label"
              value={draft.instructions}
              onChange={(e) => update('instructions', e.target.value)}
              maxLength={4000}
              rows={14}
              placeholder="You are…&#10;&#10;Goals:&#10;- …&#10;&#10;Tone:&#10;- …&#10;&#10;Boundaries:&#10;- …"
              className="form-control resize-y leading-relaxed"
            />
            <div className="flex items-center justify-between text-[11px] text-ivory-faint">
              <span>Minimum 20 characters before publishing.</span>
              <span>{draft.instructions.length} / 4000</span>
            </div>
          </div>
        )}

        {step === 'capabilities' && (
          <div className="space-y-4">
            <div>
              <h2 className="text-sm font-semibold text-ivory">Capabilities</h2>
              <p className="mt-1 text-xs text-ivory-muted max-w-xl">
                Only enabled capabilities can be used by this agent. Unavailable
                entries need connectors that do not exist yet — they cannot be
                enabled or published.
              </p>
            </div>
            <div className="grid sm:grid-cols-2 gap-2.5">
              {visibleCapabilities.map((entry) => {
                const selected = draft.capabilities.includes(entry.id);
                const disabled = !entry.available;
                return (
                  <button
                    key={entry.id}
                    type="button"
                    onClick={() => {
                      if (!disabled) toggleCapability(entry.id);
                    }}
                    aria-pressed={selected}
                    disabled={disabled}
                    className={`text-left rounded-xl border p-3.5 transition-colors ${
                      disabled
                        ? 'border-bronze-faint bg-canvas-soft/40 opacity-55 cursor-not-allowed'
                        : selected
                          ? 'border-brand-500/60 bg-brand-500/[0.08]'
                          : 'border-bronze bg-canvas-raised hover:border-bronze-light'
                    }`}
                  >
                    <div className="flex items-start gap-2.5">
                      <span
                        className={`mt-0.5 w-4 h-4 rounded border flex items-center justify-center shrink-0 ${
                          selected && !disabled
                            ? 'bg-brand-500 border-brand-500 text-ink'
                            : 'border-bronze-light'
                        }`}
                      >
                        {selected && !disabled && <Check className="w-3 h-3" />}
                      </span>
                      <span className="min-w-0">
                        <span className="flex flex-wrap items-center gap-1.5">
                          <span className="text-sm font-medium text-ivory">
                            {entry.label}
                          </span>
                          <span className="text-[9px] uppercase tracking-wider text-ivory-faint">
                            {entry.kind}
                          </span>
                          {disabled && (
                            <span className="text-[9px] rounded-full border border-bronze px-1.5 py-0.5 text-ivory-faint">
                              {entry.requires_connector
                                ? `needs ${entry.requires_connector}`
                                : 'unavailable'}
                            </span>
                          )}
                        </span>
                        <span className="mt-1 block text-[11px] leading-snug text-ivory-muted">
                          {entry.description}
                        </span>
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>
            {unavailableCount > 0 && (
              <button
                type="button"
                aria-expanded={showAllCaps}
                onClick={() => setShowAllCaps((value) => !value)}
                className="text-[11px] text-brand-700 hover:text-brand-800 transition-colors"
              >
                {showAllCaps
                  ? `Hide ${unavailableCount} unavailable capabilities`
                  : `Show ${unavailableCount} unavailable capabilities`}
              </button>
            )}
          </div>
        )}

        {step === 'delivery' && (
          <div className="space-y-6">
            <div>
              <h2 className="text-sm font-semibold text-ivory">Channel</h2>
              <p className="mt-1 text-xs text-ivory-muted">
                Where this agent will reply. Only PONDO chat exists today.
              </p>
              <div className="mt-3 grid sm:grid-cols-2 gap-2.5">
                {catalog.channels.map((entry) => {
                  const selected = draft.channel === entry.id;
                  return (
                    <button
                      key={entry.id}
                      type="button"
                      disabled={!entry.available}
                      onClick={() => update('channel', entry.id)}
                      className={`text-left rounded-xl border p-3.5 transition-colors ${
                        !entry.available
                          ? 'border-bronze-faint bg-canvas-soft/40 opacity-55 cursor-not-allowed'
                          : selected
                            ? 'border-brand-500/60 bg-brand-500/[0.08]'
                            : 'border-bronze bg-canvas-raised hover:border-bronze-light'
                      }`}
                    >
                      <span className="flex items-center justify-between gap-2">
                        <span className="text-sm font-medium text-ivory">{entry.label}</span>
                        {!entry.available && (
                          <span className="text-[9px] rounded-full border border-bronze px-1.5 py-0.5 text-ivory-faint">
                            {entry.requires_connector} connector
                          </span>
                        )}
                      </span>
                      <span className="mt-1 block text-[11px] leading-snug text-ivory-muted">
                        {entry.description}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
            <div>
              <h2 className="text-sm font-semibold text-ivory">Autonomy</h2>
              <p className="mt-1 text-xs text-ivory-muted">
                How much the agent is allowed to do without a human.
              </p>
              <div className="mt-3 grid sm:grid-cols-2 gap-2.5">
                {catalog.autonomy.map((entry) => {
                  const selected = draft.autonomy === entry.id;
                  return (
                    <button
                      key={entry.id}
                      type="button"
                      disabled={!entry.available}
                      onClick={() => update('autonomy', entry.id)}
                      className={`text-left rounded-xl border p-3.5 transition-colors ${
                        !entry.available
                          ? 'border-bronze-faint bg-canvas-soft/40 opacity-55 cursor-not-allowed'
                          : selected
                            ? 'border-brand-500/60 bg-brand-500/[0.08]'
                            : 'border-bronze bg-canvas-raised hover:border-bronze-light'
                      }`}
                    >
                      <span className="flex items-center justify-between gap-2">
                        <span className="text-sm font-medium text-ivory">{entry.label}</span>
                        {!entry.available && (
                          <span className="text-[9px] rounded-full border border-bronze px-1.5 py-0.5 text-ivory-faint">
                            not built
                          </span>
                        )}
                      </span>
                      <span className="mt-1 block text-[11px] leading-snug text-ivory-muted">
                        {entry.description}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        )}

        {step === 'review' && (
          <div className="space-y-5">
            <div>
              <h2 className="text-sm font-semibold text-ivory">Review</h2>
              <p className="mt-1 text-xs text-ivory-muted">
                The server re-validates on publish; this preview mirrors the
                publish checks.
              </p>
            </div>
            <dl className="grid sm:grid-cols-2 gap-3 text-sm">
              <div className="rounded-xl border border-bronze bg-canvas-raised p-3.5">
                <dt className="text-[10px] uppercase tracking-wider text-ivory-faint">Name</dt>
                <dd className="mt-1 text-ivory break-words">{draft.name.trim() || '—'}</dd>
              </div>
              <div className="rounded-xl border border-bronze bg-canvas-raised p-3.5">
                <dt className="text-[10px] uppercase tracking-wider text-ivory-faint">Purpose</dt>
                <dd className="mt-1 text-ivory break-words">{draft.purpose.trim() || '—'}</dd>
              </div>
              <div className="sm:col-span-2 rounded-xl border border-bronze bg-canvas-raised p-3.5">
                <dt className="text-[10px] uppercase tracking-wider text-ivory-faint">Description</dt>
                <dd className="mt-1 text-ivory whitespace-pre-wrap break-words">
                  {draft.description.trim() || '—'}
                </dd>
              </div>
              <div className="rounded-xl border border-bronze bg-canvas-raised p-3.5">
                <dt className="text-[10px] uppercase tracking-wider text-ivory-faint">Channel</dt>
                <dd className="mt-1 text-ivory">{labelFor(catalog.channels, draft.channel)}</dd>
              </div>
              <div className="rounded-xl border border-bronze bg-canvas-raised p-3.5">
                <dt className="text-[10px] uppercase tracking-wider text-ivory-faint">Autonomy</dt>
                <dd className="mt-1 text-ivory">{labelFor(catalog.autonomy, draft.autonomy)}</dd>
              </div>
              <div className="sm:col-span-2 rounded-xl border border-bronze bg-canvas-raised p-3.5">
                <dt className="text-[10px] uppercase tracking-wider text-ivory-faint">Capabilities</dt>
                <dd className="mt-1.5 flex flex-wrap gap-1.5">
                  {draft.capabilities.length === 0 ? (
                    <span className="text-ivory-muted">None selected</span>
                  ) : (
                    draft.capabilities.map((id) => (
                      <span
                        key={id}
                        className="rounded-full border border-bronze px-2 py-0.5 text-[11px] text-brand-700"
                      >
                        {labelFor(catalog.capabilities, id)}
                      </span>
                    ))
                  )}
                </dd>
              </div>
            </dl>

            <div
              className={`rounded-xl border p-3.5 text-xs leading-relaxed ${
                issues.length === 0
                  ? 'border-success-600/40 bg-success-100/40 text-success-400'
                  : 'border-warning-600/40 bg-warning-100/40 text-warning-400'
              }`}
            >
              <p className="font-medium">
                {issues.length === 0
                  ? 'Ready to publish after saving.'
                  : 'Still needed before publishing:'}
              </p>
              {issues.length > 0 && (
                <ul className="mt-1.5 list-disc pl-4 space-y-0.5">
                  {issues.map((issue) => (
                    <li key={issue}>{issue}</li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        )}

        {error && (
          <div role="alert" className="mt-5 rounded-xl border border-danger-600/40 bg-danger-100/40 px-3.5 py-2.5 text-xs text-danger-400">
            {error}
          </div>
        )}
        </motion.div>

        <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-bronze-faint pt-4">
          <button
            type="button"
            onClick={goBack}
            className="inline-flex items-center gap-1.5 rounded-full border border-bronze px-3.5 py-2 text-xs text-ivory-muted hover:text-ivory hover:border-bronze-light transition-colors"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            {stepIndex === 0 ? 'Cancel' : 'Back'}
          </button>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={submit}
              disabled={!canName || saving}
              className={`inline-flex items-center gap-1.5 rounded-full border px-3.5 py-2 text-xs font-medium disabled:cursor-not-allowed disabled:opacity-40 ${
                step === 'review'
                  ? 'border-brand-500 bg-brand-500 text-ink'
                  : 'border-bronze text-ivory hover:border-brand-500/50'
              }`}
            >
              {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : null}
              {editing ? 'Save changes' : 'Save draft'}
            </button>
            {step !== 'review' && (
              <button
                type="button"
                onClick={goNext}
                className="inline-flex items-center gap-1.5 rounded-full bg-brand-500 px-4 py-2 text-xs font-medium text-ink hover:bg-brand-400 transition-colors"
              >
                Continue
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
        </div>
      </div>

      <div className="mt-4 flex items-start gap-2 text-[11px] text-ivory-faint">
        <Info className="w-3.5 h-3.5 mt-0.5 shrink-0" />
        <p>
          Drafts are private to your workspace. Published agents are versioned
          and cannot be edited until paused.
        </p>
      </div>
    </motion.div>
  );
}
