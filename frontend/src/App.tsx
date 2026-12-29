import { advanced } from './studio';
import { lazy, Suspense, useState } from 'react';
import { motion, AnimatePresence, MotionConfig } from 'framer-motion';
import Sidebar, { type View } from './shared/components/Sidebar';
import TopBar from './shared/components/TopBar';
import ModalSurface from './shared/components/ModalSurface';
import ViewBoundary from './shared/components/ViewBoundary';
import ViewSkeleton from './shared/components/ViewSkeleton';
import HomeView from './features/home/HomeView';
import type { CustomerIntelligenceReport } from './services/connectorTypes';

const ChatView = lazy(() => import('./features/chat/ChatView'));
const DashboardView = lazy(() => import('./features/dashboard/DashboardView'));
const LeadsView = lazy(() => import('./features/leads/LeadsView'));
const SettingsView = lazy(() => import('./features/settings/SettingsView'));
const VisionView = lazy(() => import('./features/vision/VisionView'));
const AgentsView = lazy(() => import('./features/agents/AgentsView'));
const ConnectorsView = lazy(() => import('./features/connectors/ConnectorsView'));
const WhatsAppInbox = lazy(() => import('./features/whatsapp/WhatsAppInbox'));
const AutomationsView = lazy(() => import('./features/automations/AutomationsView'));

export default function App() {
  const [activeView, setActiveView] = useState<View>(advanced ? 'home' : 'whatsapp-inbox');
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  /** Prompt handed from the Home composer into a fresh chat session. */
  const [chatPrompt, setChatPrompt] = useState<string | null>(null);
  /** Active conversation ID remembered across tab switches. */
  const [activeChatId, setActiveChatId] = useState<string | null>(null);
  /** Bumped on every Home hand-off so ChatView mounts cleanly for the new prompt. */
  const [chatKey, setChatKey] = useState(0);
  /** Customer report selected in WhatsApp Reports to prefill Automations scheduler. */
  const [scheduleTarget, setScheduleTarget] = useState<CustomerIntelligenceReport | null>(null);
  const [whatsappTab, setWhatsappTab] = useState<'inbox' | 'deals' | 'reports' | 'bulk' | 'reviews' | undefined>(undefined);

  const navigate = (view: View) => {
    if (view !== 'chat') {
      setChatPrompt(null);
    }
    if (view !== 'whatsapp-inbox') {
      setWhatsappTab(undefined);
    }
    setActiveView(!advanced && !['whatsapp-inbox','analytics','leads','connectors','settings'].includes(view) ? 'whatsapp-inbox' : view);
    setMobileNavOpen(false);
  };

  const openWhatsAppTab = (tab: 'inbox' | 'deals' | 'reports' | 'bulk' | 'reviews') => {
    setWhatsappTab(tab);
    setActiveView('whatsapp-inbox');
    setMobileNavOpen(false);
  };

  const openScheduleForReport = (report: CustomerIntelligenceReport) => {
    setScheduleTarget(report);
    setActiveView(advanced ? 'automations' : 'whatsapp-inbox');
    setMobileNavOpen(false);
  };

  /** Opens a specific existing chat session cleanly from Home suggestions. */
  const openExistingChat = (chatId: string) => {
    setChatPrompt(null);
    setActiveChatId(chatId);
    setChatKey((k) => k + 1);
    setActiveView('chat');
    setMobileNavOpen(false);
  };
  /** Home composer / assistant card → live PONDO AI conversation. */
  const askPondo = (prompt: string) => {
    setActiveChatId(null);
    setChatPrompt(prompt);
    setChatKey((k) => k + 1);
    setActiveView('chat');
    setMobileNavOpen(false);
  };

  return (
    <MotionConfig reducedMotion="user">
      <div className="min-h-screen supports-[height:100dvh]:min-h-dvh bg-canvas font-sans">
      <div className="relative flex min-h-screen supports-[height:100dvh]:min-h-dvh">
        {/* Desktop sidebar */}
        <aside className="hidden lg:block sticky top-0 h-screen supports-[height:100dvh]:h-dvh z-30">
          <Sidebar activeView={activeView} onNavigate={navigate} />
        </aside>

        {/* Mobile drawer */}
        <AnimatePresence>
          {mobileNavOpen && (
            <ModalSurface label="Workspace navigation" onClose={() => setMobileNavOpen(false)} dismissAt="(min-width: 1024px)">
              <motion.button
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                aria-label="Close navigation"
                tabIndex={-1}
                onClick={() => setMobileNavOpen(false)}
                className="fixed inset-0 z-40 bg-ink/30 backdrop-blur-sm lg:hidden cursor-default"
              />
              <motion.div
                initial={{ x: -280 }}
                animate={{ x: 0 }}
                exit={{ x: -280 }}
                transition={{ type: 'tween', duration: 0.2, ease: 'easeOut' }}
                className="fixed inset-y-0 left-0 z-50 lg:hidden"
              >
                <Sidebar
                  activeView={activeView}
                  onNavigate={navigate}
                  mobile
                  onClose={() => setMobileNavOpen(false)}
                />
              </motion.div>
            </ModalSurface>
          )}
        </AnimatePresence>

        {/* Main column — fixed viewport height; pages scroll inside <main> */}
        <div className="flex-1 flex flex-col min-w-0 h-screen supports-[height:100dvh]:h-dvh overflow-hidden">
          <TopBar
            activeView={activeView}
            onOpenMobileNav={() => setMobileNavOpen(true)}
            onNavigate={navigate}
          />

          <main
            className={`min-h-0 flex-1 px-3 pt-4 sm:px-6 sm:pt-5 xl:px-10 [@media(min-width:640px)_and_(max-height:680px)]:sm:pt-3 ${
              activeView === 'chat' || activeView === 'whatsapp-inbox'
                ? 'overflow-hidden pb-3 sm:pb-5 [@media(min-width:640px)_and_(max-height:680px)]:pb-3'
                : 'overflow-y-auto pb-[max(1rem,env(safe-area-inset-bottom))] [@media(min-width:640px)_and_(max-height:680px)]:pb-3'
            }`}
          >
              <motion.div
                key={activeView === 'chat' ? `chat-${chatKey}` : activeView}
                initial={{ y: 3 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.18 }}
                className={'mx-auto w-full max-w-[1440px] ' + (
                  activeView === 'chat' || activeView === 'whatsapp-inbox'
                    ? 'h-full'
                    : activeView === 'home'
                      ? 'h-full sm:h-auto'
                      : ''
                )}
              >
                <ViewBoundary>
                <Suspense fallback={<ViewSkeleton view={activeView} />}>
                {activeView === 'home' && (
                  <HomeView
                    onAsk={askPondo}
                    onOpenChat={openExistingChat}
                    onNavigate={navigate}
                    onOpenWhatsAppTab={openWhatsAppTab}
                  />
                )}

                {activeView === 'chat' && (
                  <ChatView
                    key={chatKey}
                    initialPrompt={chatPrompt ?? undefined}
                    onConsumePrompt={() => setChatPrompt(null)}
                    activeChatId={activeChatId}
                    onSelectChatId={setActiveChatId}
                    onNavigate={navigate}
                  />
                )}

                {activeView === 'analytics' && <DashboardView />}

                {activeView === 'leads' && <LeadsView />}

                {activeView === 'agents' && <AgentsView />}

                {activeView === 'whatsapp-inbox' && (
                  <WhatsAppInbox
                    onNavigate={navigate}
                    onScheduleCustomer={openScheduleForReport}
                    initialTab={whatsappTab}
                    onConsumeInitialTab={() => setWhatsappTab(undefined)}
                  />
                )}

                {activeView === 'connectors' && (
                  <ConnectorsView onNavigate={navigate} />
                )}

                {activeView === 'automations' && (
                  <AutomationsView
                    onNavigate={navigate}
                    onOpenCustomerReports={() => openWhatsAppTab('reports')}
                    prefillCustomer={scheduleTarget}
                    onConsumePrefill={() => setScheduleTarget(null)}
                  />
                )}

                {activeView === 'settings' && <SettingsView onNavigate={navigate} />}

                {activeView === 'vision' && <VisionView />}
                </Suspense>
                </ViewBoundary>
              </motion.div>
          </main>
        </div>
      </div>
      </div>
    </MotionConfig>
  );
}
