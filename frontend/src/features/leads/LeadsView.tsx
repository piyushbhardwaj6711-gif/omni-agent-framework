import { useEffect, useMemo, useState } from 'react';
import { Flame, Sun, Snowflake, Users, RefreshCw } from 'lucide-react';
import { useAuth } from '../auth/AuthProvider';
import LeadCard from '../dashboard/LeadCard';
import ViewSkeleton from '../../shared/components/ViewSkeleton';
import CountUp from '../../shared/components/CountUp';
import Card from '../../shared/components/Card';
import { useNewIds } from '../../shared/hooks/useNewIds';
import { api } from '../../services/api';
import type { Lead } from '../../services/types';

/**
 * Leads page — lists every lead for the tenant via the existing
 * GET /api/leads endpoint. Loading, empty and error states are all handled;
 * no simulated data is introduced here.
 */
export default function LeadsView() {
  const {hasPermission}=useAuth();
  const [busy,setBusy]=useState(false);
  const change=async(id:string,value:string)=>{
    if (busy || !window.confirm(value==='erase'?'Permanently erase this lead and its linked WhatsApp history? This cannot be undone.':'Mark this lead as '+value+'?')) return;
    setBusy(true);
    try {
      if(value==='erase') await api.eraseLead(id); else await api.recordOutcome(id,value);
      await fetchLeads();
    } catch {setError('Could not update the lead. Refresh and check your permissions.')}
    finally {setBusy(false)}
  };
  const [leads, setLeads] = useState<Lead[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const leadIds = useMemo(() => leads.map((lead) => lead.id), [leads]);
  const newIds = useNewIds(leadIds, { enabled: !loading });

  const fetchLeads = async () => {
    setError(null);
    try {
      const res = await api.getLeads();
      setLeads(Array.isArray(res) ? res : []);
    } catch {
      setError(
        'Could not load leads. Check that the backend server is reachable and try again.',
      );
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  };

  useEffect(() => {
    fetchLeads();
  }, []);

  const handleRefresh = () => {
    setRefreshing(true);
    fetchLeads();
  };

  if (loading) {
    return <ViewSkeleton view="leads" />;
  }

  if (error && leads.length === 0) {
    return (
      <div className="space-y-4 pb-12">
        <LeadsHeader onRefresh={handleRefresh} refreshing={refreshing} />
        <Card className="p-10 text-center">
          <p role="alert" className="text-sm text-danger-700 font-medium">{error}</p>
          <button
            onClick={handleRefresh}
            className="mt-5 inline-flex items-center gap-2 px-4 py-2 rounded-full bg-brand-500 text-ink text-sm font-semibold hover:bg-brand-hover transition-colors"
          >
            <RefreshCw className="w-4 h-4" />
            Retry
          </button>
        </Card>
      </div>
    );
  }

  const hotCount = leads.filter((l) => l.temperature === 'HOT').length;
  const warmCount = leads.filter((l) => l.temperature === 'WARM').length;
  const coldCount = leads.filter(
    (l) => l.temperature !== 'HOT' && l.temperature !== 'WARM',
  ).length;

  return (
    <div className="space-y-6 pb-12">
      <LeadsHeader onRefresh={handleRefresh} refreshing={refreshing} />

      {error && (
        <div role="alert" className="rounded-xl border border-danger-600/45 bg-danger-100 px-4 py-3 text-xs font-medium text-danger-700">
          {error}
        </div>
      )}

      {/* Temperature summary — computed from the real lead list */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <Card className="p-4">
          <div className="flex items-center justify-between text-ivory-muted">
            <span className="text-xs font-bold uppercase tracking-wider">All Leads</span>
            <Users className="w-4 h-4 text-brand-700" />
          </div>
          <div className="mt-2 text-2xl font-bold text-ivory">
            <CountUp value={leads.length} />
          </div>
        </Card>
        <Card className="p-4">
          <div className="flex items-center justify-between text-ivory-muted">
            <span className="text-xs font-bold uppercase tracking-wider text-danger-700">Hot</span>
            <Flame className="w-4 h-4 text-danger-700" />
          </div>
          <div className="mt-2 text-2xl font-bold text-danger-700">
            <CountUp value={hotCount} />
          </div>
        </Card>
        <Card className="p-4">
          <div className="flex items-center justify-between text-ivory-muted">
            <span className="text-xs font-bold uppercase tracking-wider text-warning-700">Warm</span>
            <Sun className="w-4 h-4 text-warning-700" />
          </div>
          <div className="mt-2 text-2xl font-bold text-warning-700">
            <CountUp value={warmCount} />
          </div>
        </Card>
        <Card className="p-4">
          <div className="flex items-center justify-between text-ivory-muted">
            <span className="text-xs font-bold uppercase tracking-wider text-brand-800">Cold</span>
            <Snowflake className="w-4 h-4 text-brand-800" />
          </div>
          <div className="mt-2 text-2xl font-bold text-brand-800">
            <CountUp value={coldCount} />
          </div>
        </Card>
      </div>

      {/* Lead list */}
      <div className="space-y-3">
        {leads.map((lead) => (
          <div key={lead.id}><LeadCard lead={lead} isNew={newIds.has(lead.id)} />
            <div className="flex flex-wrap gap-3 p-2 text-sm font-medium">
             {hasPermission('leads:write') && ['won','lost'].map(v=><button key={v} disabled={busy} className="rounded-lg border border-bronze px-3 py-2" onClick={()=>void change(lead.id,v)}>Mark {v}</button>)}
             {hasPermission('leads:delete') && <button className="ml-auto text-danger-700" disabled={busy} onClick={()=>void change(lead.id,'erase')}>Erase data</button>}
            </div></div>
        ))}
        {leads.length === 0 && (
          <Card className="p-10 text-center">
            <p className="text-sm text-ivory-muted">
              No leads yet. Leads are created automatically when customers
              interact with PONDO AI.
            </p>
          </Card>
        )}
      </div>
    </div>
  );
}

function LeadsHeader({
  onRefresh,
  refreshing,
}: {
  onRefresh: () => void;
  refreshing: boolean;
}) {
  return (
    <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
      <div>
        <h1 className="text-2xl font-bold text-ivory tracking-tight">Leads</h1>
        <p className="text-xs text-ivory-muted mt-1">
          Every customer lead captured and scored by PONDO AI
        </p>
      </div>
      <button
        onClick={onRefresh}
        disabled={refreshing}
        className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-bronze text-xs font-semibold text-ivory-muted bg-canvas-raised hover:text-ivory hover:border-bronze-light transition-colors disabled:opacity-60"
      >
        <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin' : ''}`} />
        Refresh
      </button>
    </div>
  );
}
