import type { View } from './Sidebar';

interface ViewSkeletonProps {
  view: View | 'auth';
}

function Bar({ className = '' }: { className?: string }) {
  return <div className={`skeleton-shimmer rounded-lg ${className}`} />;
}

function CardGrid({ count = 4, metrics = false, columns = '' }) {
  return (
    <div className={`grid gap-3 ${columns || (metrics ? 'grid-cols-2 md:grid-cols-4' : 'sm:grid-cols-2')}`}>
      {Array.from({ length: count }, (_, index) => (
        <div key={index} className={`rounded-2xl border border-bronze bg-canvas-soft p-4 ${metrics ? 'space-y-3' : 'min-h-40 space-y-4 sm:p-5'}`}>
          <div className="flex items-center justify-between gap-3">
            <Bar className={metrics ? 'h-3 w-20' : 'h-10 w-10 rounded-xl'} />
            <Bar className={metrics ? 'h-4 w-4' : 'h-5 w-16 rounded-full'} />
          </div>
          <Bar className={metrics ? 'h-7 w-12' : 'h-4 w-2/3'} />
          <Bar className={metrics ? 'h-2 w-20' : 'h-3 w-4/5'} />
        </div>
      ))}
    </div>
  );
}

function ConversationLayout() {
  return (
    <div className="flex h-full min-h-48 gap-3">
      <div className="hidden w-[216px] shrink-0 space-y-5 rounded-2xl border border-bronze bg-canvas-soft p-4 md:block">
        <Bar className="mb-7 h-5 w-28" />
        {[0, 1, 2].map((row) => <Bar key={row} className="h-11 w-full" />)}
      </div>
      <div className="flex min-w-0 flex-1 flex-col rounded-2xl border border-bronze bg-canvas-soft">
        <div className="flex items-center gap-3 border-b border-bronze p-3">
          <Bar className="h-10 w-10 rounded-full" /><Bar className="h-4 w-28" />
        </div>
        <div className="flex-1 space-y-4 overflow-hidden bg-canvas/55 p-4">
          <Bar className="h-16 w-3/4 rounded-2xl" /><Bar className="ml-auto h-10 w-1/2 rounded-2xl" />
        </div>
        <div className="border-t border-bronze p-3"><Bar className="h-11 w-full rounded-xl" /></div>
      </div>
    </div>
  );
}

export default function ViewSkeleton({ view }: ViewSkeletonProps) {
  const conversation = view === 'chat' || view === 'whatsapp-inbox';
  const catalog = view === 'agents' || view === 'connectors';
  const metrics = view === 'analytics' || view === 'leads' || view === 'automations';
  return (
    <div role="status" aria-label="Loading content" className={conversation ? 'h-full' : ''}>
      <span className="sr-only">Loading {view === 'auth' ? 'account access' : 'workspace content'}…</span>
      <div aria-hidden="true" className={conversation ? 'h-full' : ''}>
        {conversation ? <ConversationLayout /> : view === 'auth' ? (
          <div className="mx-auto w-full max-w-[430px] space-y-5 rounded-3xl border border-bronze bg-canvas-overlay p-6 sm:p-8">
            <Bar className="h-11 w-full" /><Bar className="h-7 w-2/3" />
            <Bar className="h-3 w-1/4" /><Bar className="h-11 w-full" />
            <Bar className="h-3 w-1/4" /><Bar className="h-11 w-full" /><Bar className="h-11 w-full" />
          </div>
        ) : view === 'home' ? (
          <div className="mx-auto max-w-6xl space-y-6">
            <div className="home-assistant relative space-y-5 rounded-3xl border border-bronze bg-canvas-overlay p-6 sm:p-8">
              <Bar className="h-10 w-2/3" /><Bar className="h-4 w-1/2" />
              <div className="rounded-2xl border border-bronze bg-canvas-soft p-5"><Bar className="h-20 w-full" /></div>
            </div>
            <CardGrid columns="grid-cols-2 xl:grid-cols-4" />
          </div>
        ) : (
          <div className={`space-y-5 ${catalog ? 'mx-auto max-w-5xl' : view === 'settings' ? 'max-w-3xl' : ''}`}>
            <div className="flex min-h-14 items-center justify-between gap-4">
              <div className="flex-1 space-y-2"><Bar className="h-7 w-36" /><Bar className="h-3 w-2/3 max-w-sm" /></div>
              <Bar className="h-9 w-20" />
            </div>
            {catalog && <Bar className="h-10 w-full" />}
            {metrics && <CardGrid metrics count={view === 'analytics' ? 5 : 4} columns={view === 'analytics' ? 'grid-cols-2 xl:grid-cols-5' : 'grid-cols-2 md:grid-cols-4'} />}
            <CardGrid count={catalog ? 4 : 2} columns={view === 'analytics' ? 'lg:grid-cols-[2fr_1fr]' : catalog ? 'sm:grid-cols-2' : 'grid-cols-1'} />
          </div>
        )}
      </div>
    </div>
  );
}
