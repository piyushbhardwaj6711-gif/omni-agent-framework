import { lazy, useCallback, useEffect, useMemo, useState } from 'react';
import { motion } from 'framer-motion';
import {
  AlertTriangle,
  Bot,
  ChevronRight,
  Plus,
  RefreshCw,
  Sparkles,
} from 'lucide-react';
import { getAgentCatalog, listAgents } from '../../services/agents';
import type { Agent, AgentCatalog } from '../../services/agentTypes';
import { ApiError } from '../../services/api';
import { useAuth } from '../auth/AuthProvider';
import ViewSkeleton from '../../shared/components/ViewSkeleton';

const AgentWizard = lazy(() => import('./AgentWizard'));
const AgentDetail = lazy(() => import('./AgentDetail'));

type Mode = 'list' | 'create' | 'detail' | 'edit';

const STATUS_STYLES: Record<string, string> = {
  draft: 'border-bronze-light bg-canvas-raised text-ivory-muted',
  active: 'border-success-600/45 bg-success-100 text-success-700',
  paused: 'border-warning-600/45 bg-warning-100 text-warning-700',
};

function StatusBadge({ status }: { status: string }) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-semibold capitalize ${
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

function formatDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleDateString(undefined, {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  });
}

export default function AgentsView() {
  const { hasPermission } = useAuth();
  const canWrite = hasPermission('agents:write');
  const canPublish = hasPermission('agents:publish');
  const canDelete = hasPermission('agents:delete');

  const [catalog, setCatalog] = useState<AgentCatalog | null>(null);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [mode, setMode] = useState<Mode>('list');
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [nextCatalog, nextAgents] = await Promise.all([
        getAgentCatalog(),
        listAgents(),
      ]);
      setCatalog(nextCatalog);
      setAgents(nextAgents);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : 'Could not load agents. Check that the server is running.',
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const selected = useMemo(
    () => agents.find((agent) => agent.id === selectedId) ?? null,
    [agents, selectedId],
  );

  const upsert = (agent: Agent) => {
    setAgents((current) => {
      const index = current.findIndex((item) => item.id === agent.id);
      if (index === -1) return [agent, ...current];
      const copy = [...current];
      copy[index] = agent;
      return copy;
    });
  };

  const openAgent = (agent: Agent) => {
    setSelectedId(agent.id);
    setMode('detail');
  };

  if (mode === 'create' && catalog) {
    return (
      <AgentWizard
        catalog={catalog}
        onCancel={() => setMode('list')}
        onSaved={(agent) => {
          upsert(agent);
          setSelectedId(agent.id);
          setMode('detail');
        }}
      />
    );
  }

  if (mode === 'edit' && catalog && selected) {
    return (
      <AgentWizard
        catalog={catalog}
        initial={selected}
        onCancel={() => setMode('detail')}
        onSaved={(agent) => {
          upsert(agent);
          setSelectedId(agent.id);
          setMode('detail');
        }}
      />
    );
  }

  if (mode === 'detail' && catalog && selected) {
    return (
      <AgentDetail
        agent={selected}
        catalog={catalog}
        canWrite={canWrite}
        canPublish={canPublish}
        canDelete={canDelete}
        onBack={() => setMode('list')}
        onEdit={() => setMode('edit')}
        onChanged={upsert}
        onDuplicated={(copy) => {
          upsert(copy);
          setSelectedId(copy.id);
        }}
        onDeleted={() => {
          setAgents((current) =>
            current.filter((agent) => agent.id !== selected.id),
          );
          setSelectedId(null);
          setMode('list');
        }}
      />
    );
  }

  if (loading && !catalog) return <ViewSkeleton view="agents" />;

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.2 }}
      className="max-w-5xl mx-auto pb-16"
    >
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-ivory tracking-tight">AI Agents</h1>
          <p className="mt-1 text-sm text-ivory-muted">
            Build workspace agents that answer customers and use real tools.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void load()}
            disabled={loading}
            aria-label="Refresh agents"
            className="p-2 rounded-full border border-bronze text-ivory-muted hover:text-ivory hover:border-bronze-light disabled:opacity-40 transition-colors"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
          </button>
          {canWrite && (
            <button
              type="button"
              onClick={() => setMode('create')}
              disabled={!catalog}
              className="inline-flex items-center gap-1.5 rounded-full bg-brand-500 px-4 py-2 text-xs font-medium text-ink hover:bg-brand-hover disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
            >
              <Plus className="w-3.5 h-3.5" />
              New agent
            </button>
          )}
        </div>
      </div>

      <div className="mt-4 flex items-start gap-2 rounded-xl border border-bronze bg-canvas-soft/80 px-3.5 py-2.5 text-xs leading-relaxed text-ivory-muted">
        <Sparkles className="w-4 h-4 mt-0.5 shrink-0 text-brand-700" />
        <p>
          Agents run in PONDO Chat and connected WhatsApp Business workflows. Gmail, Calendar, Voice, and Sheets channels are coming later.
        </p>
      </div>

      {error && !loading && (
        <div role="alert" className="mt-6 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-danger-600/45 bg-danger-100 px-3.5 py-3 text-xs font-medium text-danger-700">
          <span className="flex items-start gap-2">
            <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
            {error}
          </span>
          <button
            type="button"
            onClick={() => void load()}
            className="rounded-full border border-bronze bg-canvas-soft px-3 py-1.5 text-ivory hover:border-bronze-light transition-colors"
          >
            Retry
          </button>
        </div>
      )}

      {!loading && !error && agents.length === 0 && (
        <div className="mt-8 rounded-2xl border border-bronze bg-canvas-overlay p-8 text-center">
          <span className="mx-auto w-12 h-12 rounded-2xl border border-bronze bg-canvas-raised flex items-center justify-center">
            <Bot className="w-5 h-5 text-brand-700" />
          </span>
          <h2 className="mt-3 text-base font-semibold text-ivory">
            No agents in this workspace yet
          </h2>
          <p className="mt-1 text-sm text-ivory-muted max-w-md mx-auto">
            Start with a buyer-qualification agent: it can search live
            inventory, calculate EMI and offer site visits in PONDO chat.
          </p>
          {!canWrite && (
            <p className="mt-3 text-xs text-ivory-muted">
              Ask a workspace owner or admin to create agents.
            </p>
          )}
        </div>
      )}

      {agents.length > 0 && (
        <div className="mt-5 grid gap-3 sm:grid-cols-2">
          {agents.map((agent) => (
            <button
              key={agent.id}
              type="button"
              onClick={() => openAgent(agent)}
              className="catalog-card group flex flex-col text-left transition-colors hover:border-brand-600"
            >
              <span className="flex w-full items-start justify-between gap-3">
                <span className="flex items-center gap-2 min-w-0">
                  <span className="w-8 h-8 rounded-xl border border-bronze bg-canvas-raised flex items-center justify-center shrink-0">
                    <Bot className="w-4 h-4 text-brand-700" />
                  </span>
                  <span className="min-w-0 block">
                    <span className="block text-base font-semibold leading-tight text-ivory break-words">
                      {agent.name}
                    </span>
                    <span className="block text-xs text-ivory-muted mt-0.5">
                      v{agent.version} · {formatDate(agent.updated_at)}
                    </span>
                  </span>
                </span>
                <StatusBadge status={agent.status} />
              </span>

              <span className="mt-2.5 block text-sm text-ivory-muted line-clamp-2 min-h-[2.2em]">
                {agent.purpose || agent.description || 'No purpose set yet.'}
              </span>

              <span className="mt-3 flex flex-wrap items-center gap-1.5">
                {agent.capabilities.slice(0, 3).map((id) => (
                  <span
                    key={id}
                    className="rounded-full border border-bronze px-2.5 py-0.5 text-xs font-medium text-brand-800"
                  >
                    {catalog ? labelFor(catalog.capabilities, id) : id}
                  </span>
                ))}
                {agent.capabilities.length > 3 && (
                  <span className="text-xs text-ivory-muted">
                    +{agent.capabilities.length - 3}
                  </span>
                )}
              </span>

              <span className="mt-4 flex w-full items-center justify-between gap-3 border-t border-bronze-faint pt-3">
                <span className="text-xs font-medium text-ivory-muted">
                  {agent.validation.valid
                    ? 'Ready to publish'
                    : `${agent.validation.issues.length} check${
                        agent.validation.issues.length === 1 ? '' : 's'
                      } outstanding`}
                </span>
                <span className="inline-flex items-center gap-1 text-xs font-semibold text-brand-800 group-hover:underline">
                  Configure
                  <ChevronRight className="w-3.5 h-3.5 group-hover:translate-x-0.5 transition-transform" />
                </span>
              </span>
            </button>
          ))}
        </div>
      )}
    </motion.div>
  );
}
