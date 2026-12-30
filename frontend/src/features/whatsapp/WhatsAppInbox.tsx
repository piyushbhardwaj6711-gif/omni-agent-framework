import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import ViewSkeleton from '../../shared/components/ViewSkeleton';
import { Briefcase, FileBarChart2, Loader2, MessageCircle, Plug, RefreshCw } from 'lucide-react';
import {
  assignWhatsAppConversationAgent,
  closeWhatsAppConversation,
  getWhatsAppConversation,
  getWhatsAppConversationExecutions,
  getWhatsAppConversationMessages,
  getWhatsAppCustomer,
  getWhatsAppStats,
  getWhatsAppStatus,
  getWhatsAppTemplates,
  handoffWhatsAppToHuman,
  listWhatsAppConversations,
  listWhatsAppCustomerReports,
  listWhatsAppDeals,
  markWhatsAppConversationRead,
  pauseWhatsAppAI,
  refreshWhatsAppCustomerReport,
  resumeWhatsAppAI,
  sendWhatsAppConversationMessage,
  sendWhatsAppConversationTemplate,
  updateWhatsAppCustomer,
} from '../../services/connectors';
import type {
  AgentExecutionRecord,
  CustomerIntelligenceReport,
  WhatsAppConversation,
  WhatsAppCustomerDetail,
  WhatsAppDeal,
  WhatsAppInboxStats,
  WhatsAppMessageItem,
  WhatsAppStatus,
  WhatsAppTemplateItem,
} from '../../services/connectorTypes';
import type { Agent } from '../../services/agentTypes';
import { api } from '../../services/api';
import ConversationList, { type InboxFilter } from './ConversationList';
import MessageView from './MessageView';
import CustomerContext from './CustomerContext';
import ReviewsPanel from './ReviewsPanel';
import BatchPanel from './BatchPanel';
import DealsPanel from './DealsPanel';
import CustomerReportsPanel from './CustomerReportsPanel';
import { getConversationComplianceState } from './optOutHelpers';
import type { View } from '../../shared/components/Sidebar';

import { advanced } from '../../studio';
type WhatsAppTab = 'inbox' | 'deals' | 'reports' | 'bulk' | 'reviews';

interface WhatsAppInboxProps {
  onNavigate?: (view: View) => void;
  onScheduleCustomer?: (report: CustomerIntelligenceReport) => void;
  initialTab?: WhatsAppTab;
  onConsumeInitialTab?: () => void;
}

export default function WhatsAppInbox({
  onNavigate,
  onScheduleCustomer,
  initialTab,
  onConsumeInitialTab,
}: WhatsAppInboxProps) {
  const [waStatus, setWaStatus] = useState<WhatsAppStatus | null>(null);
  const [stats, setStats] = useState<WhatsAppInboxStats | null>(null);
  const [conversations, setConversations] = useState<WhatsAppConversation[]>([]);
  const [selectedConv, setSelectedConv] = useState<WhatsAppConversation | null>(null);
  const [messages, setMessages] = useState<WhatsAppMessageItem[]>([]);
  const [customer, setCustomer] = useState<WhatsAppCustomerDetail | null>(null);
  const [executions, setExecutions] = useState<AgentExecutionRecord[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [templates, setTemplates] = useState<WhatsAppTemplateItem[]>([]);
  const [deals, setDeals] = useState<WhatsAppDeal[]>([]);
  const [reports, setReports] = useState<CustomerIntelligenceReport[]>([]);
  const [pendingReviewsCount, setPendingReviewsCount] = useState(0);
  const [activeTab, setActiveTab] = useState<WhatsAppTab>(initialTab ?? 'inbox');
  const [selectedBatchId, setSelectedBatchId] = useState('');
  const [batchStatusFilter, setBatchStatusFilter] = useState('');
  const [batchOffset, setBatchOffset] = useState(0);

  useEffect(() => {
    if (!initialTab) return;
    setActiveTab(initialTab);
    onConsumeInitialTab?.();
  }, [initialTab, onConsumeInitialTab]);

  const [searchQuery, setSearchQuery] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  useEffect(() => {
    const trimmed = searchQuery.trim();
    if (!trimmed) {
      setDebouncedSearch('');
      return;
    }
    const t = window.setTimeout(() => setDebouncedSearch(trimmed), 120);
    return () => window.clearTimeout(t);
  }, [searchQuery]);
  const [filter, setFilter] = useState<InboxFilter>('all');
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState(false);
  const listRequestSeq = useRef(0);
  const [loadingThread, setLoadingThread] = useState(false);
  const [sending, setSending] = useState(false);
  const [mobileDetailsOpen, setMobileDetailsOpen] = useState(false);
  /** On phones the list and the thread are separate screens. */
  const [mobileThreadOpen, setMobileThreadOpen] = useState(false);

  const reportsByCustomerId = useMemo(() => {
    const map: Record<string, CustomerIntelligenceReport> = {};
    for (const rep of reports) {
      if (rep.customer_id) map[rep.customer_id] = rep;
    }
    return map;
  }, [reports]);

  const loadConversations = useCallback(async () => {
    const seq = ++listRequestSeq.current;
    setLoadingList(true);
    try {
      const params: Record<string, any> = {};
      if (filter === 'active') params.status = 'active';
      if (filter === 'unread') params.unread_only = true;
      if (filter === 'human') params.handler = 'human';
      if (filter === 'ai') params.handler = 'ai';
      if (debouncedSearch) params.q = debouncedSearch;

      const [convRes, statsRes, statusRes, dealsRes, repsRes, reviewsRes, questionsRes] = await Promise.all([
        listWhatsAppConversations(params),
        getWhatsAppStats(),
        getWhatsAppStatus(),
        listWhatsAppDeals().catch(() => [] as WhatsAppDeal[]),
        listWhatsAppCustomerReports().catch(() => [] as CustomerIntelligenceReport[]),
        api.whatsappReview<Array<{ state: string }>>('').catch(() => []),
        api.whatsappReview<unknown[]>('/questions').catch(() => []),
      ]);
      if (seq !== listRequestSeq.current) return;
      const nextReports = Array.isArray(repsRes) ? repsRes : [];
      const repMap: Record<string, CustomerIntelligenceReport> = {};
      for (const rep of nextReports) {
        if (rep.customer_id) repMap[rep.customer_id] = rep;
      }
      const rawConvs = convRes.conversations ?? [];
      const nextConvs =
        filter === 'paused'
          ? rawConvs.filter((conv) => {
              const compliance = getConversationComplianceState(conv, repMap[conv.customer_id]);
              return compliance.isOptedOut || compliance.isServerPaused || conv.handler_type === 'paused';
            })
          : rawConvs;

      setConversations(nextConvs);
      setSelectedConv((current) =>
        current ? rawConvs.find((conv) => conv.id === current.id) ?? current : null,
      );
      setStats(statsRes);
      setWaStatus(statusRes);
      setDeals(Array.isArray(dealsRes) ? dealsRes : []);
      setReports(nextReports);
      setPendingReviewsCount(
        (Array.isArray(reviewsRes) ? reviewsRes.filter((item) => item.state === 'pending').length : 0) +
        (Array.isArray(questionsRes) ? questionsRes.length : 0),
      );
      setListError(false);
    } catch {
      if (seq === listRequestSeq.current) setListError(true);
    } finally {
      if (seq === listRequestSeq.current) setLoadingList(false);
    }
  }, [filter, debouncedSearch]);

  const activeThread = useRef('');
  const requestSequence = useRef(0);
  const loadThreadDetails = useCallback(async (conv: WhatsAppConversation) => {
    if (conv.id !== activeThread.current) return;
    const sequence = ++requestSequence.current;
    setLoadingThread(true);
    try {
      const [msgRes, custRes, execRes] = await Promise.all([
        getWhatsAppConversationMessages(conv.id),
        getWhatsAppCustomer(conv.customer_id),
        getWhatsAppConversationExecutions(conv.id),
      ]);
      if (sequence !== requestSequence.current) return;
      setMessages(msgRes.messages ?? []);
      setCustomer(custRes);
      setExecutions(execRes);
      if (conv.unread_count > 0) {
        markWhatsAppConversationRead(conv.id)
          .then(() => {
            setConversations((prev) =>
              prev.map((c) => (c.id === conv.id ? { ...c, unread_count: 0 } : c)),
            );
          })
          .catch(() => {
            // Do not fail thread loading if read receipt cannot be recorded.
          });
      }
    } catch {
      if (sequence === requestSequence.current) setListError(true);
    } finally {
      if (sequence === requestSequence.current) setLoadingThread(false);
    }
  }, []);

  useEffect(() => {
    void loadConversations();
    api.listAgents().then(setAgents).catch(() => setAgents([]));
    getWhatsAppTemplates().then(setTemplates).catch(() => setTemplates([]));
  }, [loadConversations]);

  useEffect(() => () => {
    ++listRequestSeq.current;
    ++requestSequence.current;
  }, []);

  // Light background poll every 10s (paused while tab is hidden) so incoming webhook messages appear live
  useEffect(() => {
    const poll = () => {
      if (document.hidden) return;
      void loadConversations();
      if (selectedConv) {
        void loadThreadDetails(selectedConv);
      }
    };
    const timer = setInterval(poll, 10000);
    const handleVisibilityChange = () => {
      if (!document.hidden) poll();
    };
    document.addEventListener('visibilitychange', handleVisibilityChange);
    return () => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    };
  }, [loadConversations, loadThreadDetails, selectedConv]);

  const handleSelectConversation = (conv: WhatsAppConversation) => {
    activeThread.current = conv.id;
    setMessages([]);
    setCustomer(null);
    setExecutions([]);
    setSelectedConv(conv);
    setMobileThreadOpen(true);
    setMobileDetailsOpen(false);
    void loadThreadDetails(conv);
  };

  const refreshSelected = async (updatedConv?: WhatsAppConversation) => {
    if (updatedConv && updatedConv.id !== activeThread.current) return;
    if (updatedConv) {
      setSelectedConv(updatedConv);
      setConversations((prev) =>
        prev.map((c) => (c.id === updatedConv.id ? updatedConv : c)),
      );
    }
    const target = updatedConv || selectedConv;
    if (target) {
      await loadThreadDetails(target);
    }
    await loadConversations();
  };

  const handleSendMessage = async (text: string) => {
    if (!selectedConv) return;
    setSending(true);
    try {
      await sendWhatsAppConversationMessage(selectedConv.id, text);
      void refreshSelected();
    } finally {
      setSending(false);
    }
  };

  const handleSendTemplate = async (name: string, lang: string) => {
    if (!selectedConv) return;
    setSending(true);
    try {
      await sendWhatsAppConversationTemplate(selectedConv.id, name, lang);
      void refreshSelected();
    } finally {
      setSending(false);
    }
  };

  const handleOpenConversationFromDeal = async (conversationId: string) => {
    setFilter('all');
    setSearchQuery('');
    setActiveTab('inbox');
    const existing = conversations.find((c) => c.id === conversationId);
    if (existing) {
      handleSelectConversation(existing);
      return;
    }
    try {
      const convRes = await listWhatsAppConversations();
      const fresh = convRes.conversations ?? [];
      setConversations(fresh);
      const matched = fresh.find((c) => c.id === conversationId);
      if (matched) {
        handleSelectConversation(matched);
        return;
      }
      const direct = await getWhatsAppConversation(conversationId);
      if (direct?.id) {
        setConversations((prev) =>
          prev.some((c) => c.id === direct.id) ? prev : [direct, ...prev],
        );
        handleSelectConversation(direct);
      }
    } catch {
      setListError(true);
    }
  };

  if (loadingList && !waStatus) return <ViewSkeleton view="whatsapp-inbox" />;

  return (
    <div className="flex flex-col h-full rounded-2xl border border-bronze bg-canvas-overlay overflow-hidden">
      {listError && (
        <div role="alert" className="flex items-center justify-between gap-3 border-b border-danger-200 bg-danger-100 px-4 py-3 text-sm text-danger-700">
          Couldn’t load the inbox.
          <button onClick={() => void loadConversations()} className="font-semibold underline">Try again</button>
        </div>
      )}
      {waStatus && (waStatus.emergency_stop || waStatus.tenant_restricted || waStatus.automation_paused) &&
        <div role="alert" className="bg-warning-100 text-warning-700 px-3 py-2 text-sm font-semibold">
          {waStatus.tenant_restricted && 'Workspace restricted. '}
          {waStatus.emergency_stop && 'Emergency stop active. All sends blocked. '}
          {waStatus.automation_paused && 'Automation manually paused. '}
          {onNavigate && <button className="underline" onClick={()=>onNavigate('connectors')}>Review setup</button>}
        </div>}
      {/* Top Stats & Navigation Strip */}
      <div className="space-y-2 border-b border-bronze bg-canvas-soft px-3 py-2 sm:px-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <MessageCircle className="w-4 h-4 shrink-0 text-brand-700" />
            <h1 className="text-base font-semibold text-ivory">WhatsApp</h1>
            {waStatus?.connected && !waStatus.emergency_stop && !waStatus.tenant_restricted && !waStatus.automation_paused &&
              <span className="text-xs text-ivory-muted">Automation on · subject to chat holds</span>}
            {waStatus && (
              waStatus.connected ? (
                <span className="inline-flex items-center gap-1.5 rounded-full border border-success-600/40 bg-success-100 px-2.5 py-0.5 text-xs font-semibold text-success-700 tabular-nums">
                  <span className="h-1.5 w-1.5 rounded-full bg-current status-dot-live" aria-hidden="true" />
                  {waStatus.integration_mode === 'synthetic' ? 'Test mode · Simulated' :
                   waStatus.integration_mode === 'personal_demo' ? 'Personal demo' : waStatus.display_phone_number ? `Connected · ${waStatus.display_phone_number}` : 'Connected'}
                </span>
              ) : waStatus.status === 'reconnecting' ? (
                <span
                  role="status"
                  className="inline-flex items-center gap-1.5 rounded-full border border-warning-600/45 bg-warning-100 px-2.5 py-0.5 text-xs font-semibold text-warning-700"
                >
                  <Loader2 className="h-3 w-3 shrink-0 animate-spin" aria-hidden="true" />
                  Reconnecting…
                </span>
              ) : onNavigate ? (
                <button
                  type="button"
                  onClick={() => onNavigate('connectors')}
                  className="inline-flex items-center gap-1.5 rounded-full border border-bronze bg-canvas-raised px-2.5 py-0.5 text-xs font-semibold text-ivory-muted transition-colors hover:border-brand-600 hover:text-ivory"
                >
                  <span className="h-1.5 w-1.5 rounded-full bg-current opacity-60" aria-hidden="true" />
                  Not connected
                </button>
              ) : (
                <span className="inline-flex items-center gap-1.5 rounded-full border border-bronze bg-canvas-raised px-2.5 py-0.5 text-xs font-semibold text-ivory-muted">
                  <span className="h-1.5 w-1.5 rounded-full bg-current opacity-60" aria-hidden="true" />
                  Not connected
                </span>
              )
            )}
          </div>

          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ivory-muted shrink-0">
            {stats && (
              <>
                <span>
                  Active: <strong className="text-ivory">{stats.active_conversations}</strong>
                </span>
                <span>
                  Human Handoff: <strong className="text-warning-700">{stats.human_handling}</strong>
                </span>
                <span>
                  Unread: <strong className="text-brand-800">{stats.total_unread}</strong>
                </span>
              </>
            )}
            <button
              type="button"
              onClick={() => void loadConversations()}
              className="grid place-items-center rounded-lg border border-bronze bg-canvas-overlay text-ivory-muted hover:text-ivory hover:border-bronze-light transition-colors"
              title="Refresh inbox"
              aria-label="Refresh inbox"
            >
              <RefreshCw className={`w-4 h-4 ${loadingList ? 'animate-spin' : ''}`} />
            </button>
          </div>
        </div>

        <div
          role="tablist"
          aria-label="WhatsApp views"
          className="flex w-full flex-wrap items-center gap-1 rounded-xl border border-bronze bg-canvas-raised p-1 text-xs"
        >
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'inbox'}
            onClick={() => setActiveTab('inbox')}
            className={`shrink-0 whitespace-nowrap rounded-lg px-3 py-1.5 font-semibold transition-colors ${
              activeTab === 'inbox'
                ? 'bg-brand-500 text-ink shadow-pill'
                : 'text-ivory-muted hover:text-ivory hover:bg-canvas-soft'
            }`}
          >
            Inbox
          </button>
{advanced && <>          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'deals'}
            onClick={() => setActiveTab('deals')}
            className={`shrink-0 whitespace-nowrap inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-semibold transition-colors ${
              activeTab === 'deals'
                ? 'bg-brand-500 text-ink shadow-pill'
                : 'text-ivory-muted hover:text-ivory hover:bg-canvas-soft'
            }`}
          >
            <Briefcase className="w-3.5 h-3.5" />
            Deals
            {deals.length > 0 && (
              <span className="rounded-full bg-canvas-soft px-2 py-0.5 text-xs font-bold text-ivory">
                {deals.length}
              </span>
            )}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'reports'}
            onClick={() => setActiveTab('reports')}
            className={`shrink-0 whitespace-nowrap inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-semibold transition-colors ${
              activeTab === 'reports'
                ? 'bg-brand-500 text-ink shadow-pill'
                : 'text-ivory-muted hover:text-ivory hover:bg-canvas-soft'
            }`}
          >
            <FileBarChart2 className="w-3.5 h-3.5" />
            Reports
            {reports.length > 0 && (
              <span className="rounded-full bg-canvas-soft px-2 py-0.5 text-xs font-bold text-ivory">
                {reports.length}
              </span>
            )}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'bulk'}
            onClick={() => setActiveTab('bulk')}
            className={`shrink-0 whitespace-nowrap rounded-lg px-3 py-1.5 font-semibold transition-colors ${
              activeTab === 'bulk'
                ? 'bg-brand-500 text-ink shadow-pill'
                : 'text-ivory-muted hover:text-ivory hover:bg-canvas-soft'
            }`}
          >
            Bulk messages
          </button></>}
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'reviews'}
            onClick={() => setActiveTab('reviews')}
            className={`shrink-0 whitespace-nowrap inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-semibold transition-colors ${
              activeTab === 'reviews'
                ? 'bg-brand-500 text-ink shadow-pill'
                : 'text-ivory-muted hover:text-ivory hover:bg-canvas-soft'
            }`}
          >
            Review messages
            {pendingReviewsCount > 0 && (
              <span className="rounded-full border border-warning-600/45 bg-warning-100 px-2 py-0.5 text-xs font-bold text-warning-700">
                {pendingReviewsCount}
              </span>
            )}
          </button>
        </div>
      </div>

      {activeTab === 'reviews' ? (
        <ReviewsPanel
          conversations={conversations}
          reports={reports}
          onOpenConversation={(convId) => {
            void handleOpenConversationFromDeal(convId);
          }}
          onChanged={() => {
            void loadConversations();
          }}
        />
      ) : activeTab === 'bulk' ? (
        <BatchPanel
          onReview={() => setActiveTab('reviews')}
          connection={waStatus}
          templates={templates}
          selectedBatchId={selectedBatchId}
          onSelectBatchId={setSelectedBatchId}
          statusFilter={batchStatusFilter}
          onStatusFilterChange={setBatchStatusFilter}
          offset={batchOffset}
          onOffsetChange={setBatchOffset}
        />
      ) : activeTab === 'reports' ? (
        <div className="flex-1 min-h-0 flex">
          <CustomerReportsPanel
            reports={reports}
            loading={loadingList}
            onRefreshAll={loadConversations}
            onRefreshOne={async (cid) => {
              await refreshWhatsAppCustomerReport(cid);
              await loadConversations();
            }}
            onOpenConversation={(convId) => {
              void handleOpenConversationFromDeal(convId);
            }}
            onScheduleCustomer={
              onScheduleCustomer ??
              (onNavigate ? () => onNavigate('automations') : undefined)
            }
          />
        </div>
      ) : activeTab === 'deals' ? (
        <div className="flex-1 min-h-0 flex">
          <DealsPanel
            deals={deals}
            agents={agents}
            templates={templates}
            connected={Boolean(waStatus?.connected)}
            onRefresh={loadConversations}
            onOpenConversation={(convId) => {
              void handleOpenConversationFromDeal(convId);
            }}
            onGoConnect={onNavigate ? () => onNavigate('connectors') : undefined}
          />
        </div>
      ) : waStatus && !waStatus.connected && conversations.length === 0 ? (
        <div className="flex min-h-0 flex-1 flex-col items-center overflow-auto p-4 sm:p-5">
          <div className="my-auto max-w-md space-y-3 text-center sm:space-y-4">
            <span className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl border border-bronze bg-canvas-soft [@media(max-height:650px)]:hidden">
              <MessageCircle className="w-7 h-7 text-brand-500" />
            </span>
            <h2 className="text-lg font-bold text-ivory">Connect Your WhatsApp Number</h2>
            <p className="text-xs leading-relaxed text-ivory-muted">
              Connect Meta Cloud API to receive customer messages. Add your verified answers and listings in Settings.
            </p>
            <div className="flex flex-wrap items-center justify-center gap-2">
              {onNavigate && (
                <button
                  type="button"
                  onClick={() => onNavigate('connectors')}
                  className="inline-flex items-center gap-2 rounded-xl bg-brand-500 px-4 py-2 text-xs font-semibold text-ink hover:bg-brand-hover transition-colors"
                >
                  <Plug className="w-4 h-4" />
                  Connect WhatsApp
                </button>
              )}
{advanced && (              <button
                type="button"
                onClick={() => setActiveTab('deals')}
                className="inline-flex items-center gap-2 rounded-xl border border-bronze px-4 py-2 text-xs font-semibold text-ivory hover:border-brand-500/60 transition-colors"
              >
                <Briefcase className="w-4 h-4" />
                Prepare Deals
              </button>)}
            </div>
          </div>
        </div>
      ) : (
        /* List / thread / context. Phones show one panel at a time. */
        <div className="flex-1 min-h-0 flex">
        <div
          className={`${
            mobileThreadOpen ? 'hidden md:block' : 'block'
          } w-full md:w-[232px] lg:w-[264px] xl:w-[280px] 2xl:w-[304px] shrink-0 h-full`}
        >
          <ConversationList
            conversations={conversations}
            reportsByCustomerId={reportsByCustomerId}
            selectedId={selectedConv?.id ?? null}
            onSelect={handleSelectConversation}
            searchQuery={searchQuery}
            onSearchChange={(next) => {
              setLoadingList(true);
              setSearchQuery(next);
            }}
            filter={filter}
            onFilterChange={(next) => {
              setLoadingList(true);
              setFilter(next);
            }}
            loading={loadingList}
          />
        </div>

        <div
          className={`${
            mobileThreadOpen
              ? mobileDetailsOpen
                ? 'hidden xl:flex'
                : 'flex'
              : 'hidden md:flex'
          } flex-1 min-w-0 min-h-0`}
        >
          <MessageView
            key={selectedConv?.id}
            conversation={selectedConv}
            report={
              selectedConv
                ? customer?.report ?? reportsByCustomerId[selectedConv.customer_id] ?? null
                : null
            }
            messages={messages}
            executions={executions}
            templates={templates.filter(t => t.status === 'APPROVED')}
            automationPaused={Boolean(waStatus?.automation_paused)}
            workspaceHold={Boolean(listError || !waStatus?.connected || waStatus?.emergency_stop || waStatus?.tenant_restricted)}
            simulated={waStatus?.integration_mode === 'synthetic'}
            allowTemplates={waStatus?.transport !== 'wa_web_bridge'}
            loading={loadingThread}
            sending={sending}
            onBack={() => {
              setMobileThreadOpen(false);
              setMobileDetailsOpen(false);
            }}
            onOpenDetails={() => setMobileDetailsOpen(true)}
            onSendMessage={handleSendMessage}
            onSendTemplate={handleSendTemplate}
            onHandoffToHuman={async () => {
              if (!selectedConv) return;
              const updated = await handoffWhatsAppToHuman(selectedConv.id);
              await refreshSelected(updated);
            }}
            onResumeAI={async () => {
              if (!selectedConv) return;
              const updated = await resumeWhatsAppAI(selectedConv.id);
              await refreshSelected(updated);
            }}
            onPauseAI={async () => {
              if (!selectedConv) return;
              const updated = await pauseWhatsAppAI(selectedConv.id);
              await refreshSelected(updated);
            }}
            onCloseConversation={async () => {
              if (!selectedConv) return;
              const updated = await closeWhatsAppConversation(selectedConv.id);
              await refreshSelected(updated);
            }}
          />
        </div>

        <div
          className={`${
            mobileDetailsOpen && mobileThreadOpen ? 'flex flex-1 xl:flex-none' : 'hidden xl:flex'
          } h-full min-h-0 min-w-0 xl:w-[320px] 2xl:w-[360px] shrink-0`}
        >
          <CustomerContext
            conversation={selectedConv}
            customer={customer}
            executions={executions}
            agents={agents}
            onBack={() => setMobileDetailsOpen(false)}
            onAssignAgent={async (agentId) => {
              if (!selectedConv) return;
              const updated = await assignWhatsAppConversationAgent(selectedConv.id, agentId);
              await refreshSelected(updated);
            }}
            onUpdateCustomer={async (updates) => {
              if (!customer) return;
              if (Object.keys(updates).length > 0) {
                await updateWhatsAppCustomer(customer.id, updates);
              }
              await refreshSelected();
              await loadConversations();
            }}
          />
        </div>
      </div>
      )}
    </div>
  );
}
