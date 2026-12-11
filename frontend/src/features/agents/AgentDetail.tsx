import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  Bot,
  CheckCircle2,
  ChevronRight,
  Copy,
  FlaskConical,
  History,
  Loader2,
  PauseCircle,
  Pencil,
  PlayCircle,
  Send,
  Trash2,
  X,
} from 'lucide-react';
import {
  deleteAgent,
  duplicateAgent,
  listAgentVersions,
  pauseAgent,
  publishAgent,
  testAgent,
} from '../../services/agents';
import type {
  Agent,
  AgentCatalog,
  AgentTestResult,
  AgentVersion,
} from '../../services/agentTypes';
import { ApiError } from '../../services/api';
import MilestoneToast from '../../shared/components/MilestoneToast';

interface AgentDetailProps {
  agent: Agent;
  catalog: AgentCatalog;
  canWrite: boolean;
  canPublish: boolean;
  canDelete: boolean;
  onBack: () => void;
  onEdit: () => void;
  onChanged: (agent: Agent) => void;
  onDuplicated: (agent: Agent) => void;
  onDeleted: () => void;
}

type Tab = 'overview' | 'test' | 'versions';

const STATUS_STYLES: Record<string, string> = {
  draft: 'border-bronze-light bg-canvas-raised text-ivory-muted',
  active: 'border-success-600/40 bg-success-100/50 text-success-400',
  paused: 'border-warning-600/40 bg-warning-100/50 text-warning-400',
};

function StatusBadge({ status }: { status: string }) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium uppercase tracking-wider ${
        STATUS_STYLES[status] ?? STATUS_STYLES.draft
      }`}
    >
      <span
        className={`w-1.5 h-1.5 rounded-full bg-current ${
          status === 'active' ? 'status-dot-live' : ''
        }`}
      />
      {status}
    </span>
  );
}

function labelFor(entries: AgentCatalog['capabilities'], id: string): string {
  return entries.find((entry) => entry.id === id)?.label ?? id;
}

function formatDate(value: string | null | undefined): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleString(undefined, {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export default function AgentDetail({
  agent,
  catalog,
  canWrite,
  canPublish,
  canDelete,
  onBack,
  onEdit,
  onChanged,
  onDuplicated,
  onDeleted,
}: AgentDetailProps) {
  const [tab, setTab] = useState<Tab>('overview');
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [milestoneOpen, setMilestoneOpen] = useState(false);

  const [versions, setVersions] = useState<AgentVersion[] | null>(null);
  const [versionsLoading, setVersionsLoading] = useState(false);
  const [versionsError, setVersionsError] = useState<string | null>(null);

  const [testMessage, setTestMessage] = useState(
    '3BHK in Baner under 90 lakhs with home loan',
  );
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<AgentTestResult | null>(null);
  const [testError, setTestError] = useState<string | null>(null);

  const issues = agent.validation.issues;
  const canEdit = canWrite && agent.status !== 'active';

  useEffect(() => {
    setTab('overview');
    setConfirmDelete(false);
    setError(null);
    setTestResult(null);
    setTestError(null);
    setVersions(null);
    setVersionsError(null);
  }, [agent.id]);

  useEffect(() => {
    if (tab !== 'versions') return;
    let active = true;
    setVersionsLoading(true);
    setVersionsError(null);
    listAgentVersions(agent.id)
      .then((result) => {
        if (active) setVersions(result);
      })
      .catch((err) => {
        if (active) {
          setVersionsError(
            err instanceof ApiError
              ? err.message
              : 'Could not load version history.',
          );
        }
      })
      .finally(() => {
        if (active) setVersionsLoading(false);
      });
    return () => {
      active = false;
    };
  }, [tab, agent.id]);

  const runAction = async (key: string, action: () => Promise<Agent>) => {
    if (busy) return;
    setBusy(key);
    setError(null);
    try {
      const updated = await action();
      onChanged(updated);
      if (key === 'publish') setMilestoneOpen(true);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : 'That action failed. Please try again.',
      );
    } finally {
      setBusy(null);
    }
  };

  const handleDuplicate = async () => {
    if (busy) return;
    setBusy('duplicate');
    setError(null);
    try {
      const copy = await duplicateAgent(agent.id);
      onDuplicated(copy);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : 'Could not duplicate this agent.',
      );
    } finally {
      setBusy(null);
    }
  };

  const handleDelete = async () => {    if (busy) return;
    setBusy('delete');
    setError(null);
    try {
      await deleteAgent(agent.id);
      onDeleted();
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : 'Could not delete this agent.',
      );
      setBusy(null);
    }
  };

  const handleTest = async () => {
    const message = testMessage.trim();
    if (!message || testing) return;
    setTesting(true);
    setTestError(null);
    try {
      setTestResult(await testAgent(agent.id, message));
    } catch (err) {
      setTestError(
        err instanceof ApiError
          ? err.message
          : 'Could not run the test preview.',
      );
    } finally {
      setTesting(false);
    }
  };

  const entityEntries = testResult
    ? Object.entries(testResult.entities).filter(
        ([, value]) => value !== null && value !== undefined && value !== '',
      )
    : [];

  return (
    <div className="max-w-4xl mx-auto pb-16">
      <button
        type="button"
        onClick={onBack}
        className="inline-flex items-center gap-1.5 text-xs text-ivory-muted hover:text-ivory transition-colors"
      >
        <ArrowLeft className="w-3.5 h-3.5" />
        All agents
      </button>

      <div className="mt-3 flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="w-9 h-9 rounded-xl border border-bronze bg-canvas-raised flex items-center justify-center">
              <Bot className="w-4 h-4 text-brand-400" />
            </span>
            <h1 className="text-2xl font-bold text-ivory tracking-tight break-words">
              {agent.name}
            </h1>
            <StatusBadge status={agent.status} />
            <span className="text-[10px] text-ivory-faint">
              v{agent.version} · {formatDate(agent.updated_at)}
            </span>
          </div>
          <p className="mt-2 text-sm text-ivory-muted max-w-2xl">
            {agent.purpose || agent.description || 'No purpose set yet.'}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {canEdit && (
            <button
              type="button"
              onClick={onEdit}
              className="inline-flex items-center gap-1.5 rounded-full border border-bronze px-3 py-1.5 text-[11px] text-ivory hover:border-bronze-light transition-colors"
            >
              <Pencil className="w-3.5 h-3.5" />
              Edit
            </button>
          )}
          {canWrite && (
            <button
              type="button"
              onClick={handleDuplicate}
              disabled={busy !== null}
              className="inline-flex items-center gap-1.5 rounded-full border border-bronze px-3 py-1.5 text-[11px] text-ivory hover:border-bronze-light disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
            >
              {busy === 'duplicate' ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Copy className="w-3.5 h-3.5" />
              )}
              Duplicate
            </button>
          )}
          {agent.status === 'active' && canWrite && (
            <button
              type="button"
              onClick={() => runAction('pause', () => pauseAgent(agent.id))}
              disabled={busy !== null}
              className="inline-flex items-center gap-1.5 rounded-full border border-bronze px-3 py-1.5 text-[11px] text-ivory hover:border-bronze-light disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
            >
              {busy === 'pause' ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <PauseCircle className="w-3.5 h-3.5" />
              )}
              Pause
            </button>
          )}
          {agent.status !== 'active' && canPublish && (
            <button
              type="button"
              onClick={() => runAction('publish', () => publishAgent(agent.id))}
              disabled={busy !== null}
              className="inline-flex items-center gap-1.5 rounded-full bg-brand-500 px-3.5 py-1.5 text-[11px] font-medium text-ink hover:bg-brand-400 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
            >
              {busy === 'publish' ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : agent.status === 'paused' ? (
                <PlayCircle className="w-3.5 h-3.5" />
              ) : (
                <CheckCircle2 className="w-3.5 h-3.5" />
              )}
              {agent.status === 'paused' ? 'Resume' : 'Publish'}
            </button>
          )}
          {canDelete && agent.status !== 'active' && !confirmDelete && (
            <button
              type="button"
              onClick={() => setConfirmDelete(true)}
              className="inline-flex items-center gap-1.5 rounded-full border border-bronze px-3 py-1.5 text-[11px] text-ivory-muted hover:text-danger-400 hover:border-danger-600/50 transition-colors"
            >
              <Trash2 className="w-3.5 h-3.5" />
              Delete
            </button>
          )}
        </div>
      </div>

      {(error || (issues.length > 0 && agent.status !== 'active')) && (
        <div className="mt-4 space-y-2">
          {error && (
            <div className="flex items-start gap-2 rounded-xl border border-danger-600/40 bg-danger-100/40 px-3.5 py-2.5 text-xs text-danger-400">
              <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
              <span>{error}</span>
            </div>
          )}
          {issues.length > 0 && agent.status !== 'active' && (
            <div className="rounded-xl border border-warning-600/40 bg-warning-100/40 px-3.5 py-2.5 text-xs text-warning-400">
              <p className="font-medium">
                {issues.length} check{issues.length === 1 ? '' : 's'} block publishing
              </p>
              <ul className="mt-1 list-disc pl-4 space-y-0.5">
                {issues.map((issue) => (
                  <li key={`${issue.field}-${issue.message}`}>{issue.message}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      {confirmDelete && (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-danger-600/40 bg-danger-100/40 px-3.5 py-3 text-xs text-danger-400">
          <span>
            Delete <strong>{agent.name}</strong> and its version history? This
            cannot be undone.
          </span>
          <span className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleDelete}
              disabled={busy !== null}
              className="inline-flex items-center gap-1.5 rounded-full bg-danger-600 px-3 py-1.5 font-medium text-ink hover:bg-danger-500 disabled:opacity-40 transition-colors"
            >
              {busy === 'delete' ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Trash2 className="w-3.5 h-3.5" />
              )}
              Confirm delete
            </button>
            <button
              type="button"
              onClick={() => setConfirmDelete(false)}
              className="inline-flex items-center gap-1 rounded-full border border-bronze px-3 py-1.5 text-ivory-muted hover:text-ivory transition-colors"
            >
              <X className="w-3.5 h-3.5" />
              Cancel
            </button>
          </span>
        </div>
      )}

      {/* Tabs */}
      <div className="mt-6 flex flex-wrap items-center gap-1 border-b border-bronze">
        {(
          [
            { id: 'overview', label: 'Overview', icon: Bot },
            { id: 'test', label: 'Test preview', icon: FlaskConical },
            { id: 'versions', label: 'Versions', icon: History },
          ] as const
        ).map((entry) => {
          const Icon = entry.icon;
          return (
            <button
              key={entry.id}
              type="button"
              onClick={() => setTab(entry.id)}
              aria-pressed={tab === entry.id}
              className={`-mb-px inline-flex min-h-10 items-center gap-1.5 rounded-t-lg border-b-2 px-3 py-2 text-xs font-medium transition-colors ${
                tab === entry.id
                  ? 'border-brand-600 bg-brand-100 text-brand-800'
                  : 'border-transparent text-ivory-muted hover:text-ivory'
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              {entry.label}
            </button>
          );
        })}
      </div>

      {tab === 'overview' && (
        <div className="mt-5 grid gap-4 lg:grid-cols-[1.5fr_1fr]">
          <div className="space-y-4">
            <section className="rounded-2xl border border-bronze bg-canvas-overlay p-4">
              <h2 className="text-[10px] font-semibold uppercase tracking-wider text-ivory-faint">
                Description
              </h2>
              <p className="mt-2 text-sm text-ivory whitespace-pre-wrap">
                {agent.description || 'No description yet.'}
              </p>
            </section>
            <section className="rounded-2xl border border-bronze bg-canvas-overlay p-4">
              <h2 className="text-[10px] font-semibold uppercase tracking-wider text-ivory-faint">
                Instructions
              </h2>
              <pre className="mt-2 text-xs leading-relaxed text-ivory whitespace-pre-wrap break-words font-sans">
                {agent.instructions || 'No instructions yet.'}
              </pre>
            </section>
          </div>

          <div className="space-y-4">
            <section className="rounded-2xl border border-bronze bg-canvas-overlay p-4">
              <h2 className="text-[10px] font-semibold uppercase tracking-wider text-ivory-faint">
                Configuration
              </h2>
              <dl className="mt-2 space-y-2 text-xs">
                <div className="flex items-center justify-between gap-3">
                  <dt className="text-ivory-muted">Channel</dt>
                  <dd className="text-ivory">{labelFor(catalog.channels, agent.channel)}</dd>
                </div>
                <div className="flex items-center justify-between gap-3">
                  <dt className="text-ivory-muted">Autonomy</dt>
                  <dd className="text-ivory">{labelFor(catalog.autonomy, agent.autonomy)}</dd>
                </div>
                <div className="flex items-center justify-between gap-3">
                  <dt className="text-ivory-muted">Version</dt>
                  <dd className="text-ivory">v{agent.version}</dd>
                </div>
                <div className="flex items-center justify-between gap-3">
                  <dt className="text-ivory-muted">Published</dt>
                  <dd className="text-ivory">{formatDate(agent.published_at)}</dd>
                </div>
                <div className="flex items-center justify-between gap-3">
                  <dt className="text-ivory-muted">Updated</dt>
                  <dd className="text-ivory">{formatDate(agent.updated_at)}</dd>
                </div>
              </dl>
            </section>

            <section className="rounded-2xl border border-bronze bg-canvas-overlay p-4">
              <h2 className="text-[10px] font-semibold uppercase tracking-wider text-ivory-faint">
                Capabilities
              </h2>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {agent.capabilities.length === 0 ? (
                  <span className="text-xs text-ivory-muted">None enabled</span>
                ) : (
                  agent.capabilities.map((id) => (
                    <span
                      key={id}
                      className="rounded-full border border-bronze px-2 py-0.5 text-[11px] text-brand-700"
                    >
                      {labelFor(catalog.capabilities, id)}
                    </span>
                  ))
                )}
              </div>
            </section>
          </div>
        </div>
      )}

      {tab === 'test' && (
        <div className="mt-5 space-y-4">
          <div className="rounded-2xl border border-bronze bg-canvas-overlay p-4">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-ivory">Test the routing</h2>
                <p className="mt-1 text-xs text-ivory-muted max-w-xl">
                  Runs the real rules engine to show how a message would be
                  interpreted and which enabled tool would handle it.
                </p>
              </div>
              <span className="rounded-full border border-bronze px-2 py-0.5 text-[10px] text-ivory-faint">
                Rules engine
              </span>
            </div>
            <div className="mt-3 flex flex-col sm:flex-row gap-2">
              <input
                type="text"
                name="pondo_agent_test_message"
                autoComplete="off"
                autoCorrect="on"
                autoCapitalize="sentences"
                spellCheck={true}
                enterKeyHint="send"
                data-lpignore="true"
                data-1p-ignore="true"
                data-bwignore="true"
                data-form-type="other"
                value={testMessage}
                onChange={(e) => setTestMessage(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    handleTest();
                  }
                }}
                maxLength={1000}
                placeholder="Ask the agent something…"
                aria-label="Test message"
                className="flex-1 rounded-xl border border-bronze bg-canvas-raised px-3.5 py-2.5 text-base sm:text-sm text-ivory placeholder-ivory-faint focus:outline-none focus:ring-2 focus:ring-brand-500/40 focus:border-transparent"
              />
              <button
                type="button"
                onClick={handleTest}
                disabled={testing || testMessage.trim().length === 0}
                className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-brand-500 px-4 py-2.5 text-xs font-medium text-ink hover:bg-brand-400 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
              >
                {testing ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <Send className="w-3.5 h-3.5" />
                )}
                Run test
              </button>
            </div>
            {testError && (
              <p className="mt-2 text-xs text-danger-400">{testError}</p>
            )}
          </div>

          {testResult && (
            <div className="rounded-2xl border border-bronze bg-canvas-overlay p-4">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[10px] uppercase tracking-wider text-ivory-faint">
                  Intent
                </span>
                <span className="rounded-full border border-bronze px-2 py-0.5 text-[11px] text-ivory">
                  {testResult.intent}
                </span>
                <ChevronRight className="w-3 h-3 text-ivory-faint" />
                <span className="text-[10px] uppercase tracking-wider text-ivory-faint">
                  Tool
                </span>
                <span className="rounded-full border border-bronze px-2 py-0.5 text-[11px] text-ivory">
                  {labelFor(catalog.capabilities, testResult.matched_capability)}
                </span>
              </div>

              <dl className="mt-3 grid sm:grid-cols-3 gap-2 text-[11px]">
                <div className="rounded-lg border border-bronze-faint bg-canvas-raised px-2.5 py-2">
                  <dt className="text-ivory-faint">Enabled on agent</dt>
                  <dd className={testResult.capability_enabled ? 'text-success-400' : 'text-warning-400'}>
                    {testResult.capability_enabled ? 'Yes' : 'No'}
                  </dd>
                </div>
                <div className="rounded-lg border border-bronze-faint bg-canvas-raised px-2.5 py-2">
                  <dt className="text-ivory-faint">Tool available</dt>
                  <dd className={testResult.capability_available ? 'text-success-400' : 'text-warning-400'}>
                    {testResult.capability_available ? 'Yes' : 'No'}
                  </dd>
                </div>
                <div className="rounded-lg border border-bronze-faint bg-canvas-raised px-2.5 py-2">
                  <dt className="text-ivory-faint">Would execute</dt>
                  <dd className={testResult.tool_available ? 'text-success-400' : 'text-warning-400'}>
                    {testResult.tool_available ? 'Yes' : 'No'}
                  </dd>
                </div>
              </dl>

              {entityEntries.length > 0 && (
                <div className="mt-3">
                  <p className="text-[10px] uppercase tracking-wider text-ivory-faint">
                    Extracted entities
                  </p>
                  <div className="mt-1.5 flex flex-wrap gap-1.5">
                    {entityEntries.map(([key, value]) => (
                      <span
                        key={key}
                        className="rounded-full border border-bronze px-2 py-0.5 text-[11px] text-ivory-muted"
                      >
                        {key}: <span className="text-ivory">{String(value)}</span>
                      </span>
                    ))}
                  </div>
                </div>
              )}

              <ul className="mt-3 space-y-1 text-[11px] text-ivory-muted">
                {testResult.notes.map((note) => (
                  <li key={note} className="flex items-start gap-1.5">
                    <span className="mt-1.5 w-1 h-1 rounded-full bg-brand-500 shrink-0" />
                    {note}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      {tab === 'versions' && (
        <div className="mt-5 space-y-3">
          {versionsLoading && (
            <div className="flex items-center gap-2 text-xs text-ivory-muted py-6">
              <Loader2 className="w-4 h-4 animate-spin text-brand-500" />
              Loading version history…
            </div>
          )}
          {versionsError && (
            <p className="text-xs text-danger-400">{versionsError}</p>
          )}
          {versions !== null && versions.length === 0 && (
            <div className="rounded-2xl border border-bronze bg-canvas-overlay p-6 text-center">
              <History className="w-5 h-5 text-ivory-faint mx-auto" />
              <p className="mt-2 text-sm text-ivory">No published versions yet.</p>
              <p className="mt-1 text-xs text-ivory-muted">
                Publishing this agent creates an immutable snapshot.
              </p>
            </div>
          )}
          {versions !== null &&
            versions.map((version) => {
              const snapshot = version.snapshot ?? {};
              const capabilities = Array.isArray(snapshot.capabilities)
                ? (snapshot.capabilities as string[])
                : [];
              return (
                <div
                  key={version.id}
                  className="catalog-card"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="rounded-full bg-brand-500/15 border border-brand-500/40 px-2 py-0.5 text-[10px] font-medium text-brand-700">
                        v{version.version}
                      </span>
                      <span className="text-sm text-ivory">
                        {String(snapshot.name ?? agent.name)}
                      </span>
                    </div>
                    <span className="text-xs tabular-nums text-ivory-muted">
                      {formatDate(version.created_at)}
                    </span>
                  </div>
                  <p className="mt-1.5 text-[11px] text-ivory-muted">
                    {String(snapshot.purpose ?? '')}
                  </p>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {capabilities.map((id) => (
                      <span
                        key={id}
                        className="rounded-full border border-bronze px-2 py-0.5 text-[10px] text-ivory-muted"
                      >
                        {labelFor(catalog.capabilities, id)}
                      </span>
                    ))}
                  </div>
                </div>
              );
            })}
        </div>
      )}

      <MilestoneToast
        open={milestoneOpen}
        title="Agent is live"
        description={`${agent.name} is now active and ready for conversations.`}
        onClose={() => setMilestoneOpen(false)}
      />
    </div>
  );
}
