import { motion } from 'framer-motion';
import {
  MessageSquare,
  Database,
  PhoneCall,
  Clock,
  Cpu,
  BrainCircuit,
  Target,
  BarChart3,
  TrendingUp,
  Layers,
  Workflow,
  Building2,
  CheckCircle2,
  ArrowRight,
  ShieldAlert,
} from 'lucide-react';
import Badge from '../../shared/components/Badge';

interface CapabilityCard {
  title: string;
  description: string;
  icon: any;
  category: string;
  stage: 'Built (Preview)' | 'In Workspace' | 'Planned (V2–V5)';
  availabilityLabel: string;
  features: string[];
}

const CAPABILITIES: CapabilityCard[] = [
  {
    title: 'WhatsApp Channels (Linked Device & Cloud API)',
    description: 'Connectors supports Personal WhatsApp Linked Device and Meta Cloud API configuration, plus Inbox handoff and STOP compliance.',
    icon: MessageSquare,
    category: 'Omnichannel',
    stage: 'In Workspace',
    availabilityLabel: 'Available in Connectors & Inbox (mocked in preview)',
    features: ['Inbox & Human Handoff', 'Opt-out (STOP) Hold', 'Review-Gated Sends', 'Cloud API Setup'],
  },
  {
    title: 'Bi-Directional CRM Sync',
    description: 'External adapters for LeadSquared, Sell.Do, Zoho, Salesforce and HubSpot with event deduplication.',
    icon: Database,
    category: 'Integrations',
    stage: 'Planned (V2–V5)',
    availabilityLabel: 'Planned external integration',
    features: ['Real-time Webhooks', 'Stage Transitions', 'Activity Logging', 'Task Auto-creation'],
  },
  {
    title: 'Voice AI & Telephony',
    description: 'Autonomous conversational voice agent powered by Whisper + low-latency TTS for outbound call qualification.',
    icon: PhoneCall,
    category: 'Omnichannel',
    stage: 'Planned (V2–V5)',
    availabilityLabel: 'Planned capability',
    features: ['Telephony Bridge', 'Objection Analysis', 'Talk-to-Listen Ratio', 'Live Agent Transfer'],
  },
  {
    title: 'Multi-Agent LangGraph Core',
    description: 'Supervisor-specialist agent network: Property Search, Knowledge RAG, Negotiation, and Finance specialists.',
    icon: Cpu,
    category: 'Agent System',
    stage: 'Planned (V2–V5)',
    availabilityLabel: 'Planned expansion (single-agent builder active now)',
    features: ['State Checkpointing', 'Human-in-the-loop Interrupts', 'SSE Streaming', 'Step & Token Budgets'],
  },
  {
    title: 'Calibrated Conversion ML',
    description: 'LightGBM + PyTorch Tabular ensemble with Optuna tuning and isotonic calibration for 30/60/90-day purchase prediction.',
    icon: BrainCircuit,
    category: 'Machine Learning',
    stage: 'Planned (V2–V5)',
    availabilityLabel: 'Planned ML pipeline',
    features: ['SHAP Global & Local', 'Brier Score ECE < 0.05', 'Festive Seasonality', 'Fairness Slices'],
  },
  {
    title: 'Causal Uplift & Profit Engine',
    description: 'T-Learner and Contextual Bandits to optimize Expected Profit: EP(i, a) = P(convert|i, a) × NetValue(i) - Cost(a).',
    icon: TrendingUp,
    category: 'Decision Engine',
    stage: 'Planned (V2–V5)',
    availabilityLabel: 'Planned capability',
    features: ['Counterfactual Policy', 'Dynamic Discount Advisor', 'Inventory Cost Balancing', 'OR-Tools Allocation'],
  },
  {
    title: 'Two-Tower Property Matcher',
    description: 'Deep neural retrieval comparing buyer intent embeddings with property inventory vectors.',
    icon: Target,
    category: 'Machine Learning',
    stage: 'Planned (V2–V5)',
    availabilityLabel: 'Planned capability',
    features: ['Vector Indexing', 'Cross-Encoder Rerank', 'Strict Constraint Filtering', 'Cold-Start Fallback'],
  },
  {
    title: 'Scheduled Follow-Ups & Nurture',
    description: 'Task & recurring follow-up scheduling with human approval queueing, customer reports, and opt-out suppression.',
    icon: Clock,
    category: 'Automation',
    stage: 'Built (Preview)',
    availabilityLabel: 'Active in Automations (requires approval)',
    features: ['IST Schedule Picker', 'Approval Queueing', 'Opt-Out Suppression', 'Emergency Kill Switch'],
  },
  {
    title: 'Revenue Simulator & Forecast',
    description: 'Monte Carlo pipeline forecast with what-if sensitivity sliders (response latency, discount elasticity).',
    icon: BarChart3,
    category: 'Intelligence',
    stage: 'Planned (V2–V5)',
    availabilityLabel: 'Planned capability',
    features: ['Confidence Intervals', 'Cohort Decay Analysis', 'Lead Source Attribution', 'CAC Payback Estimation'],
  },
  {
    title: 'Human-in-the-Loop Policy Gate',
    description: 'Operator safety controls already active in workspace: message approvals, deal price floors, handoff, and Kill AI.',
    icon: ShieldAlert,
    category: 'Governance',
    stage: 'In Workspace',
    availabilityLabel: 'Active in Review messages & Inbox',
    features: ['Message Review Queue', 'Deal Price Floor Limits', 'STOP Opt-Out Hold', 'Global AI Kill Switch'],
  },
  {
    title: 'Workspace Auth & RBAC',
    description: 'Workspace session management, user/password auth, roles/permissions, and isolated demo/preview mode.',
    icon: Layers,
    category: 'Platform Core',
    stage: 'In Workspace',
    availabilityLabel: 'Active in Settings (when auth enabled)',
    features: ['Workspace Scoping', 'Role-Based Access', 'Session Revocation', 'Demo Fallback Mode'],
  },
  {
    title: 'Multi-Business Operating Layer',
    description: 'Horizontal business operating architecture planned to extend PONDO capabilities to adjacent verticals.',
    icon: Building2,
    category: 'Platform Vision',
    stage: 'Planned (V2–V5)',
    availabilityLabel: 'Planned platform vision',
    features: ['Swappable Domain Packs', 'Generic Action Protocol', 'Universal CRM Connectors', 'Enterprise Orchestrator'],
  },
];

export default function VisionView() {
  return (
    <div className="max-w-6xl space-y-12 pb-16">
      {/* Hero Banner */}
      <div className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-[#FFF9EE] via-[#FCEFD9] to-[#F7E1BD] p-5 sm:p-12 text-ivory shadow-card border border-bronze">
        <div className="relative z-10 max-w-3xl space-y-4">
          <Badge variant="info" size="sm">
            PONDO Roadmap & Architectural Blueprint
          </Badge>

          <h1 className="text-3xl sm:text-5xl font-bold tracking-tight leading-tight">
            From Vertical Real Estate AI{' '}
            <br className="hidden sm:block" />
            <span className="text-transparent bg-clip-text bg-gradient-to-r from-brand-600 via-brand-700 to-brand-800">
              To Enterprise AI Operating Layer
            </span>
          </h1>

          <p className="text-sm sm:text-base text-ivory-muted leading-relaxed">
            PONDO combines working local workspace workflows (chat, assisted WhatsApp Inbox, review-gated bulk/scheduled sends, deals, Connectors setup, and safety controls) with planned multi-tenant and ML milestones below. Note: synthetic previews run with mocked delivery enabled.
          </p>

          <div className="pt-2 flex flex-wrap items-center gap-3 text-xs text-ivory-muted">
            <span className="flex items-center gap-1 font-semibold text-ivory">
              <CheckCircle2 className="w-4 h-4 text-success-700" /> V0 Demo Foundation
            </span>
            <span>→</span>
            <span className="font-semibold text-brand-800">V1 Assisted Workspace (Current)</span>
            <span>→</span>
            <span>V2 Platform &amp; CRMs</span>
            <span>→</span>
            <span>V3 Multi-Tenant SaaS</span>
            <span>→</span>
            <span>V4-V5 AI OS</span>
          </div>
        </div>

        {/* Ambient background accent */}
        <div className="absolute -right-20 -bottom-20 w-96 h-96 bg-brand-500/20 rounded-full blur-3xl pointer-events-none" />
      </div>

      {/* Evolution Timeline Graphic */}
      <div className="bg-canvas-overlay rounded-2xl p-6 sm:p-8 border border-bronze shadow-card space-y-6">
        <div>
          <h2 className="text-xl font-bold text-ivory">Planned Evolution Stages</h2>
          <p className="text-xs text-ivory-muted mt-0.5">
            How PONDO's modular architecture scales cleanly without throwing away early foundations
          </p>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5 gap-4">
          {[
            {
              step: 'V0',
              title: 'Interactive Demo',
              desc: 'Grounded Hinglish NLU, inventory cards, lead scoring, simulated snapshot fallback.',
              statusLabel: 'Completed',
              current: false,
            },
            {
              step: 'V1',
              title: 'Assisted Sales Workspace',
              desc: 'WhatsApp Inbox & Handoff, Linked Device & Cloud API connector setup, Deals, Schedules, Review queue, Auth/RBAC (unattended auto-send & external Calendar remain gated/planned).',
              statusLabel: 'Current',
              current: true,
            },
            {
              step: 'V2',
              title: 'Real Estate Platform',
              desc: 'Vector RAG document search, external CRM sync (LeadSquared, Sell.Do, Salesforce), Calendar sync.',
              statusLabel: 'Planned',
              current: false,
            },
            {
              step: 'V3',
              title: 'Multi-Tenant SaaS',
              desc: 'Multi-org tenant controls, custom branding, broker assignment rules, subscription billing.',
              statusLabel: 'Planned',
              current: false,
            },
            {
              step: 'V4-V5',
              title: 'Multi-Agent AI OS',
              desc: 'Multi-specialist LangGraph orchestration, causal uplift models, Voice AI, adjacent industry packs.',
              statusLabel: 'Planned',
              current: false,
            },
          ].map((item, idx) => (
            <div
              key={idx}
              className={`p-4 rounded-xl border relative flex flex-col justify-between ${
                item.current
                  ? 'bg-brand-500/10 border-brand-500/40 ring-2 ring-brand-500/20'
                  : 'bg-canvas-raised border-bronze'
              }`}
            >
              <div>
                <div className="flex items-center justify-between gap-2">
                  <span className={`text-xs font-black px-2 py-0.5 rounded ${
                    item.current
                      ? 'bg-brand-500 text-ink'
                      : 'bg-canvas-deep text-ivory-muted border border-bronze'
                  }`}>
                    {item.step}
                  </span>
                  <span className={`text-xs font-bold uppercase tracking-wider ${item.current ? 'text-brand-800' : 'text-ivory-muted'}`}>
                    {item.statusLabel}
                  </span>
                </div>
                <h3 className="text-sm font-bold text-ivory mt-2">{item.title}</h3>
                <p className="text-xs text-ivory-muted mt-1 leading-relaxed">{item.desc}</p>
              </div>

              <div className="mt-4 pt-2 border-t border-bronze-faint flex items-center text-xs font-semibold text-ivory-muted">
                <span>Stage {idx}</span>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Grid of 12 Capabilities & Roadmap Scope */}
      <div className="space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h2 className="text-xl font-bold text-ivory">Workspace &amp; Planned Capabilities</h2>
            <p className="text-xs text-ivory-muted mt-0.5">
              Reconciled view of what exists in the workspace versus planned future milestones
            </p>
          </div>
          <Badge variant="default" size="sm">
            Current + V2–V5 Roadmap
          </Badge>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
          {CAPABILITIES.map((cap, idx) => {
            const Icon = cap.icon;
            return (
              <motion.div
                key={idx}
                whileHover={{ y: -3 }}
                className="bg-canvas-overlay rounded-2xl p-5 border border-bronze shadow-card hover:border-bronze-light transition-all flex flex-col justify-between"
              >
                <div>
                  <div className="flex items-center justify-between mb-3">
                    <div className="p-2.5 rounded-xl bg-brand-100 text-brand-800 border border-brand-200">
                      <Icon className="w-5 h-5" />
                    </div>
                    <span className="text-xs font-semibold uppercase tracking-wider px-2.5 py-0.5 rounded bg-canvas-raised text-ivory-muted border border-bronze-faint">
                      {cap.stage}
                    </span>
                  </div>

                  <h3 className="text-base font-bold text-ivory leading-snug">
                    {cap.title}
                  </h3>
                  <p className="text-xs text-ivory-muted mt-1.5 leading-relaxed">
                    {cap.description}
                  </p>

                  <div className="mt-4 space-y-1.5">
                    {cap.features.map((feat, fIdx) => (
                      <div
                        key={fIdx}
                        className="flex items-center gap-1.5 text-xs text-ivory-muted"
                      >
                        <div className="w-1.5 h-1.5 rounded-full bg-brand-500 shrink-0" />
                        <span>{feat}</span>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="mt-5 pt-3 border-t border-bronze-faint flex flex-wrap items-center justify-between gap-2 text-xs text-ivory-muted">
                  <span>{cap.category}</span>
                  <span className="text-brand-800 font-medium flex items-center gap-1">
                    {cap.availabilityLabel} <ArrowRight className="w-3 h-3" />
                  </span>
                </div>
              </motion.div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
