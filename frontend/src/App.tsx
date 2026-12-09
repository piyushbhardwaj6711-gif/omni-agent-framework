import { useState } from 'react';
import { motion, AnimatePresence, MotionConfig } from 'framer-motion';
import { Zap, LayoutGrid } from 'lucide-react';
import Sidebar, { type View } from './shared/components/Sidebar';
import TopBar from './shared/components/TopBar';
import HomeView from './features/home/HomeView';
import ChatView from './features/chat/ChatView';
import DashboardView from './features/dashboard/DashboardView';
import LeadsView from './features/leads/LeadsView';
import SettingsView from './features/settings/SettingsView';
import ComingSoonView from './features/placeholder/ComingSoonView';
import VisionView from './features/vision/VisionView';
import AgentsView from './features/agents/AgentsView';
import ConnectorsView from './features/connectors/ConnectorsView';
import WhatsAppInbox from './features/whatsapp/WhatsAppInbox';
import AutomationsView from './features/automations/AutomationsView';

export default function App() {
  const [activeView, setActiveView] = useState<View>('home');
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  /** Prompt handed from the Home composer into a fresh chat session. */
  const [chatPrompt, setChatPrompt] = useState<string | null>(null);
  /** Active conversation ID remembered across tab switches. */
  const [activeChatId, setActiveChatId] = useState<string | null>(null);
  /** Bumped on every Home hand-off so ChatView mounts cleanly for the new prompt. */
  const [chatKey, setChatKey] = useState(0);

  const navigate = (view: View) => {
    if (view !== 'chat') {
      setChatPrompt(null);
    }
    setActiveView(view);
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
      {/* Ambient warm background — soft gold washes across the workspace */}
      <div aria-hidden className="pointer-events-none fixed inset-0 overflow-hidden">
        <div className="absolute -top-48 -right-32 w-[640px] h-[640px] rounded-full bg-[radial-gradient(circle,rgba(217,162,74,0.16),transparent_65%)] blur-3xl" />
        <div className="absolute top-1/3 -left-48 w-[560px] h-[560px] rounded-full bg-[radial-gradient(circle,rgba(234,190,140,0.16),transparent_65%)] blur-3xl" />
        <div className="absolute -bottom-64 right-1/4 w-[680px] h-[680px] rounded-full bg-[radial-gradient(circle,rgba(217,162,74,0.08),transparent_65%)] blur-3xl" />
      </div>

      <div className="relative flex min-h-screen supports-[height:100dvh]:min-h-dvh">
        {/* Desktop sidebar */}
        <aside className="hidden lg:block sticky top-0 h-screen supports-[height:100dvh]:h-dvh z-30">
          <Sidebar activeView={activeView} onNavigate={navigate} />
        </aside>

        {/* Mobile drawer */}
        <AnimatePresence>
          {mobileNavOpen && (
            <>
              <motion.button
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                aria-label="Close navigation"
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
            </>
          )}
        </AnimatePresence>

        {/* Main column — fixed viewport height; pages scroll inside <main> */}
        <div className="flex-1 flex flex-col min-w-0 h-screen supports-[height:100dvh]:h-dvh overflow-hidden">
          <TopBar
            onOpenMobileNav={() => setMobileNavOpen(true)}
            onNavigate={navigate}
          />

          <main className="flex-1 min-h-0 px-4 sm:px-8 lg:px-10 pb-[max(1.5rem,env(safe-area-inset-bottom))] overflow-y-auto">
            <AnimatePresence mode="wait">
              <motion.div
                key={activeView === 'chat' ? `chat-${chatKey}` : activeView}
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -8 }}
                transition={{ duration: 0.18 }}
                className={
                  activeView === 'chat' || activeView === 'whatsapp-inbox'
                    ? 'h-full'
                    : activeView === 'home'
                      ? 'h-full sm:h-auto'
                      : ''
                }
              >
                {activeView === 'home' && (
                  <HomeView
                    onAsk={askPondo}
                    onOpenChat={openExistingChat}
                    onNavigate={navigate}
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
                  <WhatsAppInbox onNavigate={navigate} />
                )}

                {activeView === 'connectors' && (
                  <ConnectorsView onNavigate={navigate} />
                )}

                {activeView === 'automations' && (
                  <AutomationsView onNavigate={navigate} />
                )}

                {activeView === 'templates' && (
                  <ComingSoonView
                    icon={LayoutGrid}
                    title="Templates"
                    description="Ready-made playbooks for your industry — lead follow-ups, booking flows, outreach sequences and more. This area unlocks once the template library is connected."
                    onNavigate={navigate}
                  />
                )}

                {activeView === 'settings' && <SettingsView onNavigate={navigate} />}

                {activeView === 'vision' && <VisionView />}
              </motion.div>
            </AnimatePresence>
          </main>
        </div>
      </div>
      </div>
    </MotionConfig>
  );
}
