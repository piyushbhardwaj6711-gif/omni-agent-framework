import { useCallback, useEffect, useState } from 'react';
import ViewSkeleton from '../../shared/components/ViewSkeleton';
import { Briefcase, FileBarChart2, MessageCircle, Plug, RefreshCw } from 'lucide-react';
import {
  assignWhatsAppConversationAgent,
  closeWhatsAppConversation,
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
import DealsPanel from './DealsPanel';
import CustomerReportsPanel from './CustomerReportsPanel';
import type { View } from '../../shared/components/Sidebar';

interface WhatsAppInboxProps {
  onNavigate?: (view: View) => void;
}

export default function WhatsAppInbox({ onNavigate }: WhatsAppInboxProps) {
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
  const [activeTab, setActiveTab] = useState<'inbox' | 'deals' | 'reports'>('inbox');

  const [searchQuery, setSearchQuery] = useState('');
  const [filter, setFilter] = useState<InboxFilter>('all');
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState(false);
  const [loadingThread, setLoadingThread] = useState(false);
  const [sending, setSending] = useState(false);
  const [mobileDetailsOpen, setMobileDetailsOpen] = useState(false);
  /** On phones the list and the thread are separate screens. */
  const [mobileThreadOpen, setMobileThreadOpen] = useState(false);

  const loadConversations = useCallback(async () => {
    setLoadingList(true);
    try {
      const params: Record<string, any> = {};
      if (filter === 'active') params.status = 'active';
      if (filter === 'unread') params.unread_only = true;
      if (filter === 'human') params.handler = 'human';
      if (filter === 'ai') params.handler = 'ai';
      if (searchQuery.trim()) params.q = searchQuery.trim();

      const [convRes, statsRes, statusRes, dealsRes, repsRes] = await Promise.all([
        listWhatsAppConversations(params),
        getWhatsAppStats(),
        getWhatsAppStatus(),
        listWhatsAppDeals().catch(() => [] as WhatsAppDeal[]),
        listWhatsAppCustomerReports().catch(() => [] as CustomerIntelligenceReport[]),
      ]);
      setConversations(convRes.conversations ?? []);
      setStats(statsRes);
      setWaStatus(statusRes);
      setDeals(Array.isArray(dealsRes) ? dealsRes : []);
      setReports(Array.isArray(repsRes) ? repsRes : []);
      setListError(false);
    } catch {
      setListError(true);
    } finally {
      setLoadingList(false);
    }
  }, [filter, searchQuery]);

  const loadThreadDetails = useCallback(async (conv: WhatsAppConversation) => {
    setLoadingThread(true);
    try {
      const [msgRes, custRes, execRes] = await Promise.all([
        getWhatsAppConversationMessages(conv.id),
        getWhatsAppCustomer(conv.customer_id),
        getWhatsAppConversationExecutions(conv.id),
      ]);
      setMessages(msgRes.messages ?? []);
      setCustomer(custRes);
      setExecutions(execRes);
      if (conv.unread_count > 0) {
        await markWhatsAppConversationRead(conv.id);
        setConversations((prev) =>
          prev.map((c) => (c.id === conv.id ? { ...c, unread_count: 0 } : c)),
        );
      }
    } finally {
      setLoadingThread(false);
    }
  }, []);

  useEffect(() => {
    void loadConversations();
    api.listAgents().then(setAgents).catch(() => setAgents([]));
    getWhatsAppTemplates().then(setTemplates).catch(() => setTemplates([]));
  }, [loadConversations]);

  // Light background poll every 10s so incoming webhook messages appear live
  useEffect(() => {
    const timer = setInterval(() => {
      void loadConversations();
      if (selectedConv) {
        void loadThreadDetails(selectedConv);
      }
    }, 10000);
    return () => clearInterval(timer);
  }, [loadConversations, loadThreadDetails, selectedConv]);

  const handleSelectConversation = (conv: WhatsAppConversation) => {
    setSelectedConv(conv);
    setMobileThreadOpen(true);
    setMobileDetailsOpen(false);
    void loadThreadDetails(conv);
  };

  const refreshSelected = async (updatedConv?: WhatsAppConversation) => {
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
      await refreshSelected();
    } finally {
      setSending(false);
    }
  };

  const handleSendTemplate = async (name: string, lang: string) => {
    if (!selectedConv) return;
    setSending(true);
    try {
      await sendWhatsAppConversationTemplate(selectedConv.id, name, lang);
      await refreshSelected();
    } finally {
      setSending(false);
    }
  };

  const handleOpenConversationFromDeal = async (conversationId: string) => {
    setActiveTab('inbox');
    const existing = conversations.find((c) => c.id === conversationId);
    if (existing) {
      handleSelectConversation(existing);
      return;
    }
    const convRes = await listWhatsAppConversations();
    const fresh = convRes.conversations ?? [];
    setConversations(fresh);
    const matched = fresh.find((c) => c.id === conversationId);
    if (matched) {
      handleSelectConversation(matched);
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
      {/* Top Stats Strip */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-bronze bg-canvas-soft px-3 py-3 sm:px-4">
        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
          <MessageCircle className="w-4 h-4 text-brand-500" />
          <h1 className="text-base font-semibold text-ivory">WhatsApp</h1>
          {waStatus?.connected && waStatus?.display_phone_number && (
            <span className="rounded-full border border-success-600/40 bg-success-100/40 px-2.5 py-0.5 text-[10px] font-medium text-success-400">
              {waStatus.display_phone_number}
            </span>
          )}
          <div role="group" aria-label="WhatsApp views" className="inline-flex max-w-full flex-wrap rounded-xl border border-bronze bg-canvas-overlay p-0.5 text-xs">
            <button
              type="button"
              aria-pressed={activeTab === 'inbox'}
              onClick={() => setActiveTab('inbox')}
              className={`rounded-md px-2.5 py-1 font-medium transition-colors ${
                activeTab === 'inbox'
                  ? 'bg-brand-500 text-ivory'
                  : 'text-ivory-muted hover:text-ivory'
              }`}
            >
              Inbox
            </button>
            <button
              type="button"
              aria-pressed={activeTab === 'deals'}
              onClick={() => setActiveTab('deals')}
              className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition-colors ${
                activeTab === 'deals'
                  ? 'bg-brand-500 text-ivory'
                  : 'text-ivory-muted hover:text-ivory'
              }`}
            >
              <Briefcase className="w-3 h-3" />
              Deals
              {deals.length > 0 && (
                <span className="rounded-full bg-canvas-soft/60 px-1.5 text-[10px]">
                  {deals.length}
                </span>
              )}
            </button>
            <button
              type="button"
              aria-pressed={activeTab === 'reports'}
              onClick={() => setActiveTab('reports')}
              className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition-colors ${
                activeTab === 'reports'
                  ? 'bg-brand-500 text-ivory'
                  : 'text-ivory-muted hover:text-ivory'
              }`}
            >
              <FileBarChart2 className="w-3 h-3" />
              Reports
              {reports.length > 0 && (
                <span className="rounded-full bg-canvas-soft/60 px-1.5 text-[10px]">
                  {reports.length}
                </span>
              )}
            </button>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 sm:gap-x-4 text-[11px] text-ivory-muted">
          {stats && (
            <>
              <span>
                Active: <strong className="text-ivory">{stats.active_conversations}</strong>
              </span>
              <span>
                Human Handoff: <strong className="text-warning-400">{stats.human_handling}</strong>
              </span>
              <span>
                Unread: <strong className="text-brand-800">{stats.total_unread}</strong>
              </span>
            </>
          )}
          <button
            type="button"
            onClick={() => void loadConversations()}
            className="grid place-items-center rounded-lg border border-bronze text-ivory-muted hover:text-ivory transition-colors"
            title="Refresh inbox"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loadingList ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>

      {activeTab === 'reports' ? (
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
            onScheduleCustomer={onNavigate ? () => onNavigate('automations') : undefined}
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
              Attach your WhatsApp Business number in Connectors so your AI agents can message
              customers and negotiate deals directly from your own number. You can also stage deals
              in the Deals tab right now.
            </p>
            <div className="flex flex-wrap items-center justify-center gap-2">
              {onNavigate && (
                <button
                  type="button"
                  onClick={() => onNavigate('connectors')}
                  className="inline-flex items-center gap-2 rounded-xl bg-brand-500 px-4 py-2 text-xs font-semibold text-ivory hover:bg-brand-600 transition-colors"
                >
                  <Plug className="w-4 h-4" />
                  Connect WhatsApp
                </button>
              )}
              <button
                type="button"
                onClick={() => setActiveTab('deals')}
                className="inline-flex items-center gap-2 rounded-xl border border-bronze px-4 py-2 text-xs font-semibold text-ivory hover:border-brand-500/60 transition-colors"
              >
                <Briefcase className="w-4 h-4" />
                Prepare Deals
              </button>
            </div>
          </div>
        </div>
      ) : (
        /* List / thread / context. Phones show one panel at a time. */
        <div className="flex-1 min-h-0 flex">
        <div
          className={`${
            mobileThreadOpen ? 'hidden md:block' : 'block'
          } w-full md:w-60 2xl:w-72 shrink-0 h-full`}
        >
          <ConversationList
            conversations={conversations}
            selectedId={selectedConv?.id ?? null}
            onSelect={handleSelectConversation}
            searchQuery={searchQuery}
            onSearchChange={setSearchQuery}
            filter={filter}
            onFilterChange={setFilter}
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
            conversation={selectedConv}
            messages={messages}
            templates={templates}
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
          } h-full min-h-0 min-w-0 xl:w-64 2xl:w-72`}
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
