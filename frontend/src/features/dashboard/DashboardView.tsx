import { useEffect, useState } from 'react';
import { motion } from 'framer-motion';
import {
  Flame,
  Sun,
  Snowflake,
  TrendingUp,
  Users,
  RefreshCw,
  Sparkles,
  ShieldCheck,
  Building,
} from 'lucide-react';
import LeadCard from './LeadCard';
import NextActionCard from './NextActionCard';
import ActivityTimeline from './ActivityTimeline';
import Card from '../../shared/components/Card';
import ViewSkeleton from '../../shared/components/ViewSkeleton';
import CountUp from '../../shared/components/CountUp';
import { api } from '../../services/api';
import type { DashboardData } from '../../services/types';
import { useAuth } from '../auth/AuthProvider';
import { CURRENT_USER, formatRole } from '../../shared/constants';

export default function DashboardView() {
  const { user, role } = useAuth();
  const displayName = user?.name ?? CURRENT_USER.name;
  const displayRole = user ? formatRole(role) : 'Senior Sales Consultant';
  const [data, setData] = useState<DashboardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [bannerAlert, setBannerAlert] = useState<{ error?: boolean; text: string } | null>(null);

  const fetchDashboard = async () => {
    try {
      const res = await api.getDashboard();
      setData(res);
    } catch (err) {
      setBannerAlert({
        error: true,
        text: err instanceof Error ? err.message : 'Failed to refresh analytics.',
      });
      setTimeout(() => setBannerAlert(null), 4000);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  };

  useEffect(() => {
    fetchDashboard();
  }, []);

  const handleRefresh = () => {
    setRefreshing(true);
    fetchDashboard();
  };

  const handleExecuteLeadAction = async (leadId: string, action: string) => {
    try {
      const res = await api.executeLeadAction(leadId, action);
      setBannerAlert({
        text: res.message || `Action recorded: "${action}".`,
      });
      setTimeout(() => setBannerAlert(null), 4000);
      await fetchDashboard();
    } catch (err) {
      setBannerAlert({
        error: true,
        text: err instanceof Error ? err.message : 'Failed to execute action.',
      });
      setTimeout(() => setBannerAlert(null), 4000);
    }
  };

  const handleNextAction = async (action: string, leadId?: string) => {
    if (leadId) {
      await handleExecuteLeadAction(leadId, action);
      return;
    }
    setBannerAlert({
      text: `Action selected: "${action}". Open Conversations or Leads to complete follow-up.`,
    });
    setTimeout(() => setBannerAlert(null), 4000);
  };

  if (loading) {
    return <ViewSkeleton view="analytics" />;
  }

  if (!data) {
    return (
      <Card className="p-6 text-center">
        <p role="alert" className="text-sm text-ivory-muted">Sales intelligence could not be loaded.</p>
        <button onClick={handleRefresh} disabled={refreshing} className="mt-3 rounded-xl border border-bronze px-4 py-2 text-sm font-medium hover:bg-canvas-raised disabled:opacity-50">
          {refreshing ? 'Refreshing…' : 'Try again'}
        </button>
      </Card>
    );
  }

  const topLeads = data?.top_leads || [];
  const nextActions = data?.next_actions || [];
  const activities = data?.recent_activities || [];
  const hasBackedPipeline =
    data.total_leads > 0 &&
    data.mode !== 'SIMULATED' &&
    Boolean(data.metrics?.pipeline_value_cr);

  return (
    <div className="space-y-6 pb-12">
      {/* Header bar */}
      <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <h1 className="text-2xl font-bold text-ivory tracking-tight">
              Salesperson Intelligence
            </h1>
          </div>
          <p className="text-xs text-ivory-muted mt-1 flex flex-wrap items-center gap-x-2 gap-y-1">
            <span>Signed in: <strong className="text-ivory">{displayName}</strong> ({displayRole})</span>
            <span className="text-ivory-muted">•</span>
            <span className="flex items-center gap-1 text-success-700 font-medium">
              <ShieldCheck className="w-3.5 h-3.5" /> Multi-Tenant Ready
            </span>
            <span className="text-ivory-muted">•</span>
            <span className="text-ivory-muted">Market: Pune, MH</span>
          </p>
        </div>

        <div className="flex items-center gap-3">
          <button
            onClick={handleRefresh}
            disabled={refreshing}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-bronze text-xs font-semibold text-ivory-muted bg-canvas-raised hover:text-ivory hover:border-bronze-light transition-colors disabled:opacity-60"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin' : ''}`} />
            Refresh Intelligence
          </button>
        </div>
      </div>

      {bannerAlert && (
        <motion.div
          role={bannerAlert.error ? 'alert' : 'status'}
          initial={{ opacity: 0, y: -8 }}
          animate={{ opacity: 1, y: 0 }}
          className={`text-xs font-medium px-4 py-2.5 rounded-lg flex items-center justify-between border ${
            bannerAlert.error
              ? 'bg-danger-100 border-danger-600/45 text-danger-700'
              : 'bg-success-100 border-success-200 text-success-700'
          }`}
        >
          <span>{bannerAlert.text}</span>
        </motion.div>
      )}

      {/* KPI Stats Row */}
      <div className="grid grid-cols-2 gap-3 xl:grid-cols-5">
        <Card className="p-4 border-l-4 border-l-brand-500">
          <div className="flex items-center justify-between text-ivory-muted">
            <span className="text-xs font-bold uppercase tracking-wider">Total Leads</span>
            <Users className="w-4 h-4 text-brand-700" />
          </div>
          <div className="mt-2 text-2xl font-bold text-ivory">
            <CountUp value={data.total_leads} />
          </div>
          <div className="text-xs text-ivory-muted mt-0.5">Active conversations</div>
        </Card>

        <Card className="p-4 border-l-4 border-l-danger-500">
          <div className="flex items-center justify-between text-ivory-muted">
            <span className="text-xs font-bold uppercase tracking-wider text-danger-700">Hot Leads</span>
            <Flame className="w-4 h-4 text-danger-700" />
          </div>
          <div className="mt-2 text-2xl font-bold text-danger-700">
            <CountUp value={data.hot_leads} />
          </div>
          <div className="text-xs text-ivory-muted mt-0.5">Score &gt; 75 / 100</div>
        </Card>

        <Card className="p-4 border-l-4 border-l-warning-500">
          <div className="flex items-center justify-between text-ivory-muted">
            <span className="text-xs font-bold uppercase tracking-wider text-warning-700">Warm Leads</span>
            <Sun className="w-4 h-4 text-warning-700" />
          </div>
          <div className="mt-2 text-2xl font-bold text-warning-700">
            <CountUp value={data.warm_leads} />
          </div>
          <div className="text-xs text-ivory-muted mt-0.5">Score 45 - 75</div>
        </Card>

        <Card className="p-4 border-l-4 border-l-peach-400">
          <div className="flex items-center justify-between text-ivory-muted">
            <span className="text-xs font-bold uppercase tracking-wider text-brand-800">Cold Leads</span>
            <Snowflake className="w-4 h-4 text-brand-800" />
          </div>
          <div className="mt-2 text-2xl font-bold text-brand-800">
            <CountUp value={data.cold_leads} />
          </div>
          <div className="text-xs text-ivory-muted mt-0.5">Exploratory stage</div>
        </Card>

        <Card className={`p-4 border-l-4 col-span-2 xl:col-span-1 ${hasBackedPipeline ? 'border-l-success-500' : 'border-l-bronze'}`}>
          <div className="flex items-center justify-between text-ivory-muted">
            <span className={`text-xs font-bold uppercase tracking-wider ${hasBackedPipeline ? 'text-success-700' : 'text-ivory-muted'}`}>
              Pipeline Est.
            </span>
            <TrendingUp className={`w-4 h-4 ${hasBackedPipeline ? 'text-success-700' : 'text-ivory-muted'}`} />
          </div>
          <div className={`mt-2 font-bold ${hasBackedPipeline ? 'text-2xl text-success-700' : 'text-xl text-ivory-muted'}`}>
            {hasBackedPipeline ? data.metrics!.pipeline_value_cr : 'Unavailable'}
          </div>
          <div className="text-xs text-ivory-muted mt-0.5">
            {hasBackedPipeline
              ? 'Calibrated Value'
              : data.total_leads === 0
                ? '— · Requires active leads with budgets'
                : '— · Requires live deal valuation'}
          </div>
        </Card>
      </div>

      {/* Main Grid: Leads on Left (2/3), Next Actions & Timeline on Right (1/3) */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Left Column: Lead Cards */}
        <div className="lg:col-span-2 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-lg font-semibold text-ivory flex items-center gap-2">
                Prioritized Sales Pipeline
              </h2>
              <p className="text-xs text-ivory-muted">
                Ranked by conversion probability and expected deal value
              </p>
            </div>
            <span className="text-xs text-brand-800 font-semibold bg-brand-500/10 border border-brand-500/20 px-2.5 py-1 rounded-md">
              {data.mode === 'SIMULATED' ? 'Simulated Snapshot' : 'Workspace Metrics'}
            </span>
          </div>

          <div className="space-y-3">
            {topLeads.map((lead) => (
              <LeadCard
                key={lead.id}
                lead={lead}
                onExecuteAction={handleExecuteLeadAction}
              />
            ))}
            {topLeads.length === 0 && (
              <Card className="p-8 text-center text-sm text-ivory-muted">
                No prioritized leads yet. Start a conversation with PONDO AI to
                generate leads.
              </Card>
            )}
          </div>
        </div>

        {/* Right Column: Next Best Actions & Timeline */}
        <div className="space-y-6">
          {/* Next Best Actions Section */}
          <div className="bg-canvas-overlay rounded-2xl p-5 border border-bronze shadow-card space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-ivory flex items-center gap-1.5">
                <Sparkles className="w-4 h-4 text-brand-700" />
                Recommended Next-Best-Actions
              </h3>
            </div>

            <div className="space-y-3">
              {nextActions.slice(0, 3).map((act, idx) => (
                <NextActionCard
                  key={idx}
                  actionItem={act}
                  onExecute={handleNextAction}
                />
              ))}
              {nextActions.length === 0 && (
                <p className="text-xs text-ivory-muted py-4 text-center">
                  No recommended actions right now.
                </p>
              )}
            </div>
          </div>

          {/* Activity / Audit Timeline */}
          <div className="bg-canvas-overlay rounded-2xl p-5 border border-bronze shadow-card space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-ivory flex items-center gap-1.5">
                <Building className="w-4 h-4 text-ivory-muted" />
                Autonomous Activity Log
              </h3>
              <span className="text-xs font-medium text-ivory-muted">Auditable</span>
            </div>

            <ActivityTimeline activities={activities} />
          </div>
        </div>
      </div>
    </div>
  );
}
